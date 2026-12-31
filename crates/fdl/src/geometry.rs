//! Preserve Parquet geometry types across the iceberg-rust serialization boundary.
use crate::manifest::DataFile;
use crate::store::{Store, check_key};
use anyhow::{Context, Result, bail, ensure};
use apache_avro::{Schema, from_avro_datum, to_avro_datum, types::Value as Avro};
use parquet::{
    basic::LogicalType,
    file::metadata::{FooterTail, ParquetMetaDataReader},
};
use serde_json::{Map, Value};
use std::{
    collections::BTreeMap,
    fs,
    io::{Read, Seek, SeekFrom},
};

/// A DuckLake catalog names the type but omits the coordinate reference system.
/// Only the footer is needed, even when a file lives exclusively on the host.
async fn footer(store: &Store, key: &str, size: u64) -> Result<Vec<u8>> {
    check_key(key)?;
    let end = size.checked_sub(8).context("truncated Parquet footer")?;
    match store {
        Store::Local(root) => {
            let mut file = fs::File::open(root.join(key))?;
            file.seek(SeekFrom::Start(end))?;
            let mut tail = [0; 8];
            file.read_exact(&mut tail)?;
            let len = FooterTail::try_from(tail)?.metadata_length();
            let start = end
                .checked_sub(len as u64)
                .context("invalid footer length")?;
            file.seek(SeekFrom::Start(start))?;
            let mut data = vec![0; len];
            file.read_exact(&mut data)?;
            Ok(data)
        }
        Store::S3(op) => {
            let tail = op.read_with(key).range(end..size).await?.to_vec();
            let len = FooterTail::try_from(tail.as_slice())?.metadata_length();
            let start = end
                .checked_sub(len as u64)
                .context("invalid footer length")?;
            Ok(op.read_with(key).range(start..end).await?.to_vec())
        }
    }
}

fn crs_name(crs: Option<&str>) -> Result<String> {
    let Some(crs) = crs else {
        return Ok("OGC:CRS84".into());
    };
    let name = if crs.trim_start().starts_with('{') {
        let proj: Value = serde_json::from_str(crs)?;
        let id = &proj["id"];
        let authority = id["authority"].as_str().context("missing CRS authority")?;
        let code = match &id["code"] {
            Value::String(s) => s.clone(),
            Value::Number(n) => n.to_string(),
            _ => bail!("missing CRS code"),
        };
        format!("{authority}:{code}")
    } else {
        crs.to_string()
    };
    ensure!(
        name.split_once(':')
            .is_some_and(|(a, b)| !a.is_empty() && !b.is_empty())
            && name
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b":_-.".contains(&c)),
        "unsupported CRS {name:?}"
    );
    Ok(name)
}

/// The Iceberg schema as written to the table metadata and the manifests.
pub struct Geometry(Value);

impl Geometry {
    pub async fn resolve<'a>(
        schema: &iceberg::spec::Schema,
        resource: &Map<String, Value>,
        store: impl Fn(&str) -> &'a Store,
        files: &[DataFile],
    ) -> Result<Self> {
        let mut ids = Vec::new();
        for f in resource["schema"]["fields"]
            .as_array()
            .context("missing fields")?
        {
            if f["fdl:type"] == "geometry" {
                ids.push(f["fdl:id"].as_i64().context("missing geometry field ID")?);
            }
        }
        let mut types = BTreeMap::new();
        for file in files.iter().filter(|_| !ids.is_empty()) {
            let key = file.file.path.as_str();
            let input = store(key);
            let mut found = BTreeMap::new();
            if let Store::Local(root) = input
                && !root.join(key).try_exists()?
                && let Some(previous) = &file.geometry
            {
                found.extend(
                    previous
                        .iter()
                        .filter(|(id, _)| ids.contains(id))
                        .map(|(&id, kind)| (id, kind.clone())),
                );
            } else {
                let bytes = footer(input, key, file.file.bytes()?)
                    .await
                    .with_context(|| format!("reading footer of {key}"))?;
                let schema = ParquetMetaDataReader::decode_schema(&bytes)?;
                for field in schema.root_schema().get_fields() {
                    let info = field.get_basic_info();
                    if !info.has_id() || !ids.contains(&i64::from(info.id())) {
                        continue;
                    }
                    let Some(LogicalType::Geometry { crs }) = info.logical_type_ref() else {
                        bail!(
                            "{key}: {} lacks a Parquet GEOMETRY annotation",
                            field.name()
                        )
                    };
                    let crs = crs_name(crs.as_deref())
                        .with_context(|| format!("{key}: {}", field.name()))?;
                    let kind = format!("geometry({crs})");
                    found.insert(i64::from(info.id()), kind);
                }
            }
            for (id, kind) in found {
                if let Some(old) = types.insert(id, kind.clone()) {
                    ensure!(
                        old == kind,
                        "{key}: conflicting CRS for field {id}: {old} and {kind}"
                    );
                }
            }
        }
        for id in ids {
            // No file names a CRS in a table without rows, so it gets the default of Iceberg.
            if files.is_empty() {
                types.insert(id, format!("geometry({})", crs_name(None)?));
            }
            ensure!(
                types.contains_key(&id),
                "cannot determine CRS for geometry field ID {id} from Parquet"
            );
        }
        // TableMetadataBuilder renumbers columns for new tables. Start from
        // the original schema so IDs still match the files after a column drop
        // and inside nested columns.
        let mut table = serde_json::to_value(schema)?;
        for field in table["fields"]
            .as_array_mut()
            .context("missing Iceberg fields")?
        {
            let id = field["id"].as_i64().context("missing field ID")?;
            if let Some(kind) = types.remove(&id) {
                ensure!(field["type"] == "binary", "unexpected geometry placeholder");
                field["type"] = Value::String(kind);
            }
        }
        ensure!(
            types.is_empty(),
            "missing geometry fields in Iceberg schema"
        );
        Ok(Self(table))
    }

    pub fn apply(self, metadata: &mut Value, last_id: i32) {
        metadata["schemas"][0] = self.0;
        metadata["last-column-id"] = last_id.into();
    }

    // The Avro object container starts with magic and a map of bytes. Only
    // change the Iceberg table schema in that map. Keep the Avro record schema,
    // sync marker, compressed blocks and all file entries intact.
    pub fn patch_manifest(&self, path: &str, length: &mut i64) -> Result<()> {
        let data = fs::read(path)?;
        let output = replace_schema(&data, &self.0)?;
        *length = i64::try_from(output.len())?;
        fs::write(path, output)?;
        Ok(())
    }
}
pub(crate) fn replace_schema(data: &[u8], schema: &Value) -> Result<Vec<u8>> {
    let mut rest = data
        .strip_prefix(b"Obj\x01")
        .context("invalid Avro manifest")?;
    let map = Schema::parse_str(r#"{"type":"map","values":"bytes"}"#)?;
    let Avro::Map(mut header) = from_avro_datum(&map, &mut rest, None)? else {
        bail!("invalid Avro header")
    };
    let Some(Avro::Bytes(bytes)) = header.get_mut("schema") else {
        bail!("missing Iceberg schema in manifest")
    };
    *bytes = serde_json::to_vec(schema)?;
    let mut output = b"Obj\x01".to_vec();
    output.extend(to_avro_datum(&map, Avro::Map(header))?);
    output.extend_from_slice(rest);
    Ok(output)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn uses_root_crs_identifier() {
        assert_eq!(crs_name(None).unwrap(), "OGC:CRS84");
        assert_eq!(crs_name(Some("EPSG:4612")).unwrap(), "EPSG:4612");
        let proj = r#"{
            "datum":{"id":{"authority":"EPSG","code":2}},
            "id":{"authority":"EPSG","code":4612}
        }"#;
        assert_eq!(crs_name(Some(proj)).unwrap(), "EPSG:4612");
        assert_eq!(
            crs_name(Some(r#"{"id":{"authority":"OGC","code":"CRS84"}}"#)).unwrap(),
            "OGC:CRS84"
        );
        for invalid in ["{}", "unknown", "EPSG:1)", "{"] {
            assert!(crs_name(Some(invalid)).is_err());
        }
    }
}
