//! `fdl push`: copy a commit to a host and write Iceberg metadata with the host's URL.

use crate::package::{self, Project, SOURCE};
use anyhow::{Context, Result, bail};
use iceberg::io::FileIO;
use iceberg::puffin::{
    Blob, CREATED_BY_PROPERTY, CompressionCodec, DELETION_VECTOR_V1, PuffinWriter,
};
use iceberg::spec::{
    DataContentType, DataFileBuilder, DataFileFormat, FormatVersion, ListType, ManifestListWriter,
    ManifestWriterBuilder, NestedField, Operation, PartitionSpec, PrimitiveType, Schema, Snapshot,
    SortOrder, Summary, TableMetadataBuilder, Type,
};
use serde_json::{Map, Value};
use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;

/// Where a host is served from (`url`) and where FDL writes its files (`dir`).
pub struct Host {
    pub name: String,
    pub url: String,
    pub dir: PathBuf,
}

/// Read a host from `fdl:publish` in the source datapackage.json.
/// Without a name, the only host or the one named `default` is used.
pub fn host(project: &Project, name: Option<&str>) -> Result<Host> {
    let source = project.source()?;
    let hosts = source
        .get("fdl:publish")
        .and_then(Value::as_object)
        .context("no hosts: add one under \"fdl:publish\" in datapackage.json")?;
    let (name, config) = match name {
        Some(n) => (
            n,
            hosts
                .get(n)
                .with_context(|| format!("host {n:?} is not in \"fdl:publish\""))?,
        ),
        None if hosts.len() == 1 => hosts.iter().next().map(|(k, v)| (k.as_str(), v)).unwrap(),
        None => (
            "default",
            hosts
                .get("default")
                .context("several hosts are configured: name one")?,
        ),
    };
    let url = config
        .get("url")
        .and_then(Value::as_str)
        .context("host needs a \"url\"")?;
    if !(url.starts_with("https://") || url.starts_with("http://") || url.starts_with("file://")) {
        bail!("host url must start with https://, http:// or file://");
    }
    let dir = config
        .get("dir")
        .and_then(Value::as_str)
        .context("host needs a \"dir\" to write to")?;
    let url = if url.ends_with('/') {
        url.to_string()
    } else {
        format!("{url}/")
    };
    Ok(Host {
        name: name.to_string(),
        url,
        dir: project.root.join(dir),
    })
}

pub fn push(project: &Project, host: &Host, id: &str) -> Result<()> {
    let manifest_path = project.commit_dir(id).join(SOURCE);
    let manifest =
        package::read_object(&manifest_path).with_context(|| format!("commit {id} not found"))?;
    let resources = package::resources(&manifest)?;
    let target = host.dir.join(manifest_name(id));
    // A pushed commit is immutable: never regenerate what readers may be reading.
    if target.exists() {
        if package::sha256_file(&target)? != package::sha256_file(&manifest_path)? {
            bail!(
                "commit {id} on host {} differs from the local commit",
                host.name
            );
        }
        return Ok(());
    }

    // 1. Data files. Files already on the host are kept; they must match.
    for resource in &resources {
        for file in files(resource)? {
            place(project, host, &file)?;
        }
    }

    // 2. Iceberg metadata, generated for this host.
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()?;
    for resource in &resources {
        runtime.block_on(write_table(project, host, id, resource))?;
    }

    // 3. The manifest, last: readers enter through it.
    fs::create_dir_all(target.parent().unwrap())?;
    let tmp = target.with_extension("json.tmp");
    fs::copy(&manifest_path, &tmp)?;
    fs::rename(&tmp, &target)?;
    Ok(())
}

/// Make sure a data file is on the host, copying it from the dataset when it is not.
/// Files that DuckLake wrote have no hash; their size is checked instead.
fn place(project: &Project, host: &Host, file: &Map<String, Value>) -> Result<()> {
    let path = file
        .get("path")
        .and_then(Value::as_str)
        .context("file entry without path")?;
    let bytes = file.get("bytes").and_then(Value::as_u64);
    let hash = file.get("hash").and_then(Value::as_str);
    let matches = |p: &Path| -> Result<bool> {
        Ok(match hash {
            Some(h) => format!("sha256:{}", package::sha256_file(p)?) == h,
            None => Some(fs::metadata(p)?.len()) == bytes,
        })
    };
    let target = host.dir.join(path);
    if target.exists() {
        if !matches(&target)? {
            bail!(
                "{path} already exists on host {} with different content",
                host.name
            );
        }
        return Ok(());
    }
    let local = project.root.join(path);
    if !local.exists() {
        bail!("{path} is neither on host {} nor in the dataset", host.name);
    }
    if !matches(&local)? {
        bail!("{path} in the dataset differs from the commit");
    }
    fs::create_dir_all(target.parent().unwrap())?;
    let tmp = target.with_extension("tmp");
    fs::copy(&local, &tmp).with_context(|| format!("cannot copy {path}"))?;
    fs::rename(&tmp, &target)?;
    Ok(())
}

fn files(resource: &Map<String, Value>) -> Result<Vec<Map<String, Value>>> {
    resource
        .get("fdl:files")
        .and_then(Value::as_array)
        .context("resource has no fdl:files; was it committed?")?
        .iter()
        .map(|f| {
            f.as_object()
                .cloned()
                .context("file entry must be an object")
        })
        .collect()
}

/// The commit manifest sits at the host root so that its relative paths
/// (`tables/…`) resolve as Data Package requires.
pub fn manifest_name(id: &str) -> String {
    format!("{id}.{SOURCE}")
}

/// Where a commit's Iceberg metadata is written on a host.
pub fn catalog_dir(id: &str) -> String {
    format!("catalog/{id}/")
}

async fn write_table(
    project: &Project,
    host: &Host,
    id: &str,
    resource: &Map<String, Value>,
) -> Result<()> {
    let name = resource
        .get("name")
        .and_then(Value::as_str)
        .context("resource without name")?;
    let table = format!("{}{name}", catalog_dir(id));
    let local = |rel: &str| host.dir.join(&table).join(rel).display().to_string();
    let public = |rel: &str| format!("{}{table}/{rel}", host.url);
    fs::create_dir_all(host.dir.join(&table).join("metadata"))?;

    let schema = schema(resource)?;
    let spec = PartitionSpec::unpartition_spec();
    let io = FileIO::new_with_fs();
    let snapshot_id = 1;
    // Derive everything that would otherwise vary between runs from the
    // commit ID, so pushing the same commit always writes the same bytes.
    let commit = uuid::Uuid::parse_str(id)?;
    let timestamp_ms = commit
        .get_timestamp()
        .map(|t| {
            let (s, n) = t.to_unix();
            (s * 1000 + u64::from(n) / 1_000_000) as i64
        })
        .context("commit IDs must be UUIDv7")?;
    let table_uuid = uuid::Uuid::new_v5(&commit, name.as_bytes());

    let mut manifest = ManifestWriterBuilder::new(
        io.new_output(local("metadata/data.avro"))?,
        Some(snapshot_id),
        Arc::new(schema.clone()),
        spec.clone(),
    )
    .build_v3_data();
    let mut total_rows = 0u64;
    let mut total_bytes = 0u64;
    for file in files(resource)? {
        let path = file
            .get("path")
            .and_then(Value::as_str)
            .context("file entry without path")?;
        let rows = file
            .get("rows")
            .and_then(Value::as_u64)
            .context("file entry without rows")?;
        let bytes = file
            .get("bytes")
            .and_then(Value::as_u64)
            .context("file entry without bytes")?;
        total_rows += rows;
        total_bytes += bytes;
        let data = DataFileBuilder::default()
            .file_path(format!("{}{path}", host.url))
            .file_format(DataFileFormat::Parquet)
            .content(DataContentType::Data)
            .record_count(rows)
            .file_size_in_bytes(bytes)
            .partition_spec_id(0)
            .build()?;
        manifest.add_file(data, 1)?;
    }
    let mut entry = manifest.write_manifest_file().await?;
    entry.manifest_path = public("metadata/data.avro");
    let mut manifests = vec![entry];

    // Deleted rows become deletion vectors in one Puffin file per table.
    // The vectors name data files by URL, so they are generated for each host.
    let deletes: Vec<(String, Map<String, Value>)> = files(resource)?
        .iter()
        .filter_map(|f| {
            Some((
                f.get("path")?.as_str()?.to_string(),
                f.get("deletes")?.as_object()?.clone(),
            ))
        })
        .collect();
    let mut deleted_rows = 0u64;
    if !deletes.is_empty() {
        let puffin = "data/deletes.puffin";
        fs::create_dir_all(host.dir.join(&table).join("data"))?;
        let output = io.new_output(local(puffin))?;
        let mut writer = PuffinWriter::new(
            &output,
            HashMap::from([(
                CREATED_BY_PROPERTY.to_string(),
                format!("fdl {}", env!("CARGO_PKG_VERSION")),
            )]),
            false,
        )
        .await?;
        // Blobs follow the 4-byte Puffin magic, uncompressed and in order.
        let mut offset = 4u64;
        let mut vectors = Vec::new();
        for (data_path, delete) in &deletes {
            let path = delete
                .get("path")
                .and_then(Value::as_str)
                .context("delete entry without path")?;
            let rows = delete
                .get("rows")
                .and_then(Value::as_u64)
                .context("delete entry without rows")?;
            let file = [host.dir.join(path), project.root.join(path)]
                .into_iter()
                .find(|p| p.exists())
                .with_context(|| format!("{path} is neither on the host nor in the dataset"))?;
            let positions = crate::ducklake::positions(&file)?;
            if positions.len() as u64 != rows {
                bail!(
                    "{path} holds {} positions, the commit says {rows}",
                    positions.len()
                );
            }
            let data = deletion_vector(&positions)?;
            let length = data.len() as u64;
            let referenced = format!("{}{data_path}", host.url);
            writer
                .add(
                    Blob::builder()
                        .r#type(DELETION_VECTOR_V1.to_string())
                        .fields(vec![ROW_POSITION_FIELD_ID])
                        .snapshot_id(-1)
                        .sequence_number(-1)
                        .data(data)
                        .properties(HashMap::from([
                            ("referenced-data-file".to_string(), referenced.clone()),
                            ("cardinality".to_string(), rows.to_string()),
                        ]))
                        .build(),
                    CompressionCodec::None,
                )
                .await?;
            vectors.push((referenced, offset, length, rows));
            offset += length;
            deleted_rows += rows;
        }
        writer.close().await?;
        let size = fs::metadata(local(puffin))?.len();
        let mut manifest = ManifestWriterBuilder::new(
            io.new_output(local("metadata/deletes.avro"))?,
            Some(snapshot_id),
            Arc::new(schema.clone()),
            spec.clone(),
        )
        .build_v3_deletes();
        for (referenced, offset, length, rows) in vectors {
            let vector = DataFileBuilder::default()
                .file_path(public(puffin))
                .file_format(DataFileFormat::Puffin)
                .content(DataContentType::PositionDeletes)
                .record_count(rows)
                .file_size_in_bytes(size)
                .partition_spec_id(0)
                .referenced_data_file(Some(referenced))
                .content_offset(Some(offset as i64))
                .content_size_in_bytes(Some(length as i64))
                .build()?;
            manifest.add_file(vector, 1)?;
        }
        let mut entry = manifest.write_manifest_file().await?;
        entry.manifest_path = public("metadata/deletes.avro");
        manifests.push(entry);
    }

    let mut list = ManifestListWriter::v3(
        io.new_output(local("metadata/snap-1.avro"))?
            .writer()
            .await?,
        snapshot_id,
        None,
        1,
        Some(0),
    );
    list.add_manifests(manifests.into_iter())?;
    list.close().await?;

    let mut summary = HashMap::from([
        (
            "added-data-files".to_string(),
            files(resource)?.len().to_string(),
        ),
        ("added-records".to_string(), total_rows.to_string()),
        ("added-files-size".to_string(), total_bytes.to_string()),
        (
            "total-data-files".to_string(),
            files(resource)?.len().to_string(),
        ),
        ("total-records".to_string(), total_rows.to_string()),
        ("total-files-size".to_string(), total_bytes.to_string()),
    ]);
    if deleted_rows > 0 {
        for key in ["added-delete-files", "total-delete-files"] {
            summary.insert(key.to_string(), deletes.len().to_string());
        }
        for key in ["added-position-deletes", "total-position-deletes"] {
            summary.insert(key.to_string(), deleted_rows.to_string());
        }
    }
    let snapshot = Snapshot::builder()
        .with_snapshot_id(snapshot_id)
        .with_sequence_number(1)
        .with_schema_id(0)
        .with_timestamp_ms(timestamp_ms)
        .with_manifest_list(public("metadata/snap-1.avro"))
        .with_row_range(0, total_rows)
        .with_summary(Summary {
            operation: Operation::Append,
            additional_properties: summary,
        })
        .build();
    let metadata = TableMetadataBuilder::new(
        schema,
        spec,
        SortOrder::unsorted_order(),
        format!("{}{table}", host.url),
        FormatVersion::V3,
        HashMap::new(),
    )?
    .assign_uuid(table_uuid)
    .set_branch_snapshot(snapshot, "main")?
    .build()?
    .metadata;
    let path = Path::new(&local("metadata/v1.metadata.json")).to_path_buf();
    let tmp = path.with_extension("json.tmp");
    fs::write(&tmp, serde_json::to_vec(&metadata)?)?;
    fs::rename(&tmp, &path)?;
    Ok(())
}

/// Iceberg's reserved field ID for the row position (`_pos`).
const ROW_POSITION_FIELD_ID: i32 = 2_147_483_545;

/// A `deletion-vector-v1` blob: big-endian length, magic, the positions as a
/// portable 64-bit Roaring bitmap, and a big-endian CRC-32 of magic and bitmap.
fn deletion_vector(positions: &[u64]) -> Result<Vec<u8>> {
    let mut bitmap = roaring::RoaringTreemap::new();
    bitmap.extend(positions.iter().copied());
    let mut body = vec![0xD1, 0xD3, 0x39, 0x64];
    bitmap.serialize_into(&mut body)?;
    let mut blob = Vec::with_capacity(body.len() + 8);
    blob.extend_from_slice(&u32::try_from(body.len())?.to_be_bytes());
    blob.extend_from_slice(&body);
    blob.extend_from_slice(&crc32fast::hash(&body).to_be_bytes());
    Ok(blob)
}

fn schema(resource: &Map<String, Value>) -> Result<Schema> {
    let fields = resource
        .get("schema")
        .and_then(|s| s.get("fields"))
        .and_then(Value::as_array)
        .context("resource has no schema.fields")?;
    let mut nested = Vec::new();
    for f in fields {
        let name = f
            .get("name")
            .and_then(Value::as_str)
            .context("field without name")?;
        let id = f
            .get("fdl:id")
            .and_then(Value::as_i64)
            .with_context(|| format!("field {name:?} has no fdl:id"))?;
        let kind = f
            .get("fdl:type")
            .and_then(Value::as_str)
            .with_context(|| format!("field {name:?} has no fdl:type"))?;
        let field_type = if kind == "list" {
            let element = f
                .get("fdl:element")
                .with_context(|| format!("list {name:?} has no fdl:element"))?;
            let element_id = element
                .get("fdl:id")
                .and_then(Value::as_i64)
                .context("list element without fdl:id")?;
            let element_type = element
                .get("fdl:type")
                .and_then(Value::as_str)
                .context("list element without fdl:type")?;
            Type::List(ListType::new(Arc::new(NestedField::list_element(
                element_id as i32,
                Type::Primitive(primitive(element_type)?),
                false,
            ))))
        } else {
            Type::Primitive(primitive(kind)?)
        };
        nested.push(Arc::new(NestedField::optional(id as i32, name, field_type)));
    }
    Ok(Schema::builder().with_fields(nested).build()?)
}

fn primitive(kind: &str) -> Result<PrimitiveType> {
    Ok(match kind {
        "boolean" => PrimitiveType::Boolean,
        "int" => PrimitiveType::Int,
        "long" => PrimitiveType::Long,
        "float" => PrimitiveType::Float,
        "double" => PrimitiveType::Double,
        "string" => PrimitiveType::String,
        "date" => PrimitiveType::Date,
        "time" => PrimitiveType::Time,
        "timestamp" => PrimitiveType::Timestamp,
        "timestamptz" => PrimitiveType::Timestamptz,
        "binary" => PrimitiveType::Binary,
        "uuid" => PrimitiveType::Uuid,
        _ if kind.starts_with("decimal(") => {
            let (p, s) = kind
                .trim_start_matches("decimal(")
                .trim_end_matches(')')
                .split_once(',')
                .context("bad decimal type")?;
            PrimitiveType::Decimal {
                precision: p.trim().parse()?,
                scale: s.trim().parse()?,
            }
        }
        _ => bail!("unknown column type {kind:?}"),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use iceberg::puffin::PuffinReader;

    #[tokio::test]
    async fn deletion_vectors_round_trip() {
        let positions = [0u64, 3, 4, 70_000, 5_000_000_000];
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("d.puffin").display().to_string();
        let io = FileIO::new_with_fs();
        let output = io.new_output(&path).unwrap();
        let mut writer = PuffinWriter::new(&output, HashMap::new(), false)
            .await
            .unwrap();
        let blob = Blob::builder()
            .r#type(DELETION_VECTOR_V1.to_string())
            .fields(vec![ROW_POSITION_FIELD_ID])
            .snapshot_id(-1)
            .sequence_number(-1)
            .data(deletion_vector(&positions).unwrap())
            .properties(HashMap::new())
            .build();
        writer.add(blob, CompressionCodec::None).await.unwrap();
        writer.close().await.unwrap();

        let reader = PuffinReader::new(io.new_input(&path).unwrap())
            .await
            .unwrap();
        let metadata = reader.file_metadata().await.unwrap().clone();
        assert_eq!(metadata.blobs()[0].offset(), 4);
        let blob = reader.blob(&metadata.blobs()[0]).await.unwrap();
        let data = blob.data();
        let length = u32::from_be_bytes(data[..4].try_into().unwrap()) as usize;
        let body = &data[4..4 + length];
        assert_eq!(&body[..4], &[0xD1, 0xD3, 0x39, 0x64]);
        let crc = u32::from_be_bytes(data[4 + length..].try_into().unwrap());
        assert_eq!(crc, crc32fast::hash(body));
        let bitmap = roaring::RoaringTreemap::deserialize_from(&body[4..]).unwrap();
        assert_eq!(bitmap.iter().collect::<Vec<_>>(), positions);
    }
}
