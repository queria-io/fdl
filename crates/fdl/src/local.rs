//! One immutable, unpartitioned Iceberg v3 snapshot per local table.
//! Resolve metadata locally and check all pointers before using them. No table
//! data or network connection is needed to compare two frozen snapshots.

use crate::{
    bounds, diff, disk,
    host::Host,
    manifest,
    project::{Project, SOURCE, STATE_DIR},
    store::{Store, check_key},
    table,
};
use anyhow::{Context, Result, ensure};
use iceberg::spec::{DataContentType, DataFileFormat, FormatVersion, Manifest, ManifestList};
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, HashMap},
    fs,
    io::Write,
    path::PathBuf,
};
use uuid::Uuid;

type Object = Map<String, Value>;

pub fn present(project: &Project, id: &str) -> Result<bool> {
    Ok(manifest::commit_ms(id).is_ok() && project.commit_dir(id).try_exists()?)
}

pub struct Target<'a> {
    root: PathBuf,
    store: Store,
    remote: Option<&'a Store>,
}

impl Target<'_> {
    pub fn input(&self, path: &str) -> &Store {
        if self.root.join(path).is_file() {
            &self.store
        } else {
            self.remote.unwrap_or(&self.store)
        }
    }
    pub fn data_url(&self, path: &str) -> Result<String> {
        check_key(path)?;
        Ok(url::Url::from_file_path(self.root.join(path))
            .map_err(|_| anyhow::anyhow!("invalid data path {path}"))?
            .into())
    }
}

fn key(path: &str) -> String {
    hex::encode(Sha256::digest(path.as_bytes()))
}

// Only store facts Iceberg cannot recover. Keys can be looked up from an
// existing data entry but cannot be used to enumerate data file locations.
pub fn annotate(doc: &mut Value, resource: &Object, files: &[manifest::DataFile]) -> Result<()> {
    let props = &mut doc["properties"];
    if resource.contains_key("path") {
        props["fdl.direct-read"] = json!("true");
    }
    for file in files {
        let id = key(&file.file.path);
        if let Some(hash) = &file.file.hash {
            props[format!("fdl.sha256.{id}")] = json!(hash);
        }
        if let Some(delete) = &file.deletes {
            // The source Parquet must survive for resuming a DuckLake build.
            let mut source = json!({"path":delete.file.path,"bytes":delete.file.bytes()?});
            if let Some(h) = &delete.file.hash {
                source["hash"] = json!(h);
            }
            props[format!("fdl.delete-source.{id}")] = json!(serde_json::to_string(&source)?);
        }
    }
    Ok(())
}

fn namespace(m: &Object) -> Result<Uuid> {
    Ok(Uuid::parse_str(
        manifest::dataset_id(m).context("missing dataset ID")?,
    )?)
}

fn table_name(resource: &Object) -> Result<&str> {
    let name = resource
        .get("name")
        .and_then(Value::as_str)
        .context("missing table name")?;
    check_key(name)?;
    ensure!(!name.contains('/'), "invalid table name");
    Ok(name)
}

pub async fn freeze(
    project: &Project,
    id: &str,
    mut m: Object,
    remote: Option<&Host>,
) -> Result<()> {
    let sequence = manifest::commit_ms(id)?;
    ensure!(
        m.get("fdl:commit").and_then(Value::as_str) == Some(id),
        "commit ID mismatch"
    );
    let ns = namespace(&m)?;
    let language = manifest::default_language(&m).to_owned();
    let root = project.root.canonicalize()?;
    let commits = root.join(STATE_DIR).join("commits");
    fs::create_dir_all(&commits)?;
    let dir = commits.join(id);
    let tmp = tempfile::tempdir_in(&commits)?;
    let host = Host {
        name: "local commit".into(),
        store: Store::Local(tmp.path().to_owned()),
        url: url::Url::from_directory_path(&dir)
            .map_err(|_| anyhow::anyhow!("invalid commit directory"))?
            .into(),
    };
    let target = Target {
        store: Store::Local(root.clone()),
        root,
        remote: remote.map(|h| &h.store),
    };
    let resources = m
        .get_mut("resources")
        .and_then(Value::as_array_mut)
        .context("missing resources")?;
    for r in resources.iter_mut().filter(|v| manifest::is_table(v)) {
        let obj = r.as_object_mut().unwrap();
        let name = table_name(obj)?;
        let uuid = Uuid::new_v5(&ns, name.as_bytes());
        table::write_table(
            &host,
            sequence,
            obj,
            &language,
            &format!("catalog/{name}"),
            uuid,
            Some(&target),
        )
        .await
        .with_context(|| format!("freezing Iceberg table {name}"))?;
        obj.shift_remove("fdl:files");
        obj.shift_remove("path");
    }
    crate::fetch::settle(project, &mut m, id)?;
    crate::descriptions::check_manifest(&Value::Object(m.clone()))?;
    disk::write_json(&tmp.path().join(SOURCE), &Value::Object(m))?;
    fs::rename(tmp.path(), dir)?;
    Ok(())
}

pub fn advance(project: &Project, id: &str) -> Result<()> {
    let state = project.root.join(STATE_DIR);
    let mut tmp = tempfile::NamedTempFile::new_in(&state)?;
    writeln!(tmp, "{id}")?;
    tmp.persist(state.join("HEAD"))?;
    Ok(())
}

fn description(project: &Project, id: &str) -> Result<Object> {
    manifest::commit_ms(id)?;
    let m = disk::read_object(&project.commit_dir(id).join(SOURCE))
        .with_context(|| format!("commit {id} not found"))?;
    ensure!(
        m.get("fdl:commit") == Some(&json!(id)),
        "commit ID mismatch for {id}"
    );
    Ok(m)
}

pub fn diff(project: &Project, before: &str, after: &str) -> Result<Vec<diff::Change>> {
    let a = description(project, before)?;
    let b = description(project, after)?;
    ensure!(
        namespace(&a)? == namespace(&b)?,
        "cannot compare different datasets"
    );
    let old = Snapshot::new(project, before, &a)?;
    let new = Snapshot::new(project, after, &b)?;
    diff::compare_with(&a, &b, &|_, t| old.read(t, None), &|_, t| new.read(t, None))
}

// The distribution writer, profile reuse and key checks still consume the
// builder's in-memory resource shape. Reconstruct it only at that boundary.
pub fn projected(project: &Project, id: &str) -> Result<Object> {
    let mut m = description(project, id)?;
    let snapshot = Snapshot::new(project, id, &m)?;
    for r in m
        .get_mut("resources")
        .and_then(Value::as_array_mut)
        .context("missing resources")?
        .iter_mut()
        .filter(|v| manifest::is_table(v))
    {
        let table = r.as_object_mut().unwrap();
        let mut files = vec![];
        let mut direct = false;
        snapshot.read(table, Some((&mut files, &mut direct)))?;
        if direct {
            table.insert(
                "path".into(),
                Value::Array(files.iter().map(|f| f["path"].clone()).collect()),
            );
        }
        table.insert("fdl:files".into(), Value::Array(files));
    }
    Ok(m)
}

pub fn distribution(project: &Project, id: &str) -> Result<Vec<u8>> {
    let mut bytes = serde_json::to_vec_pretty(&projected(project, id)?)?;
    bytes.push(b'\n');
    Ok(bytes)
}

struct Snapshot {
    dir: PathBuf,
    root: PathBuf,
    ns: Uuid,
    sequence: i64,
    language: String,
}

impl Snapshot {
    fn new(project: &Project, id: &str, m: &Object) -> Result<Self> {
        Ok(Self {
            dir: project.commit_dir(id).canonicalize()?,
            root: project.root.canonicalize()?,
            ns: namespace(m)?,
            sequence: manifest::commit_ms(id)?,
            language: manifest::default_language(m).to_owned(),
        })
    }

    fn read(
        &self,
        table: &Object,
        projection: Option<(&mut Vec<Value>, &mut bool)>,
    ) -> Result<diff::Data> {
        let name = table_name(table)?;
        let dir = self.dir.join("catalog").join(name);
        let location = url::Url::from_directory_path(&dir)
            .map_err(|_| anyhow::anyhow!("invalid table path"))?;
        let uri = location.as_str();
        let meta = dir.join("metadata");
        let doc = Value::Object(disk::read_object(&meta.join("v1.metadata.json"))?);
        let snapshot = &doc["snapshots"][0];
        ensure!(
            doc["format-version"] == 3
                && doc["location"] == uri.trim_end_matches('/')
                && doc["table-uuid"] == Uuid::new_v5(&self.ns, name.as_bytes()).to_string()
                && doc["current-snapshot-id"] == self.sequence
                && snapshot["snapshot-id"] == self.sequence
                && snapshot["manifest-list"] == format!("{uri}metadata/snap-1.avro"),
            "inconsistent Iceberg metadata for {name}"
        );
        let schema = table::schema(table, &self.language)?;
        let expected = serde_json::to_value(&schema)?;
        let mut actual = doc["schemas"][0].clone();
        // The Rust reader treats geometry as binary. Use the same substitution
        // as the writer, without changing the stored Avro or metadata JSON.
        let mut geometry = false;
        for field in actual["fields"].as_array_mut().context("missing fields")? {
            if field["type"]
                .as_str()
                .is_some_and(|v| v.starts_with("geometry("))
            {
                geometry = true;
                field["type"] = json!("binary");
            }
        }
        ensure!(
            actual == expected && doc["current-schema-id"] == actual["schema-id"],
            "schema mismatch for {name}"
        );
        let list = ManifestList::parse_with_version(
            &fs::read(meta.join("snap-1.avro")).context("missing Iceberg manifest list")?,
            FormatVersion::V3,
        )?;
        let mut data = diff::Data::default();
        let mut files = vec![];
        let mut indices = HashMap::new();
        let mut deleted = BTreeMap::new();
        let mut puffin = None;
        let mut manifests = list.entries().iter();
        ensure!(
            matches!(manifests.len(), 1 | 2),
            "unexpected manifest count for {name}"
        );
        for (index, entry) in manifests.by_ref().enumerate() {
            let filename = if index == 0 {
                "data.avro"
            } else {
                "deletes.avro"
            };
            ensure!(
                entry.manifest_path == format!("{uri}metadata/{filename}")
                    && entry.added_snapshot_id == self.sequence
                    && entry.sequence_number == self.sequence
                    && entry.partition_spec_id == 0,
                "unexpected Iceberg manifest for {name}"
            );
            let mut bytes = fs::read(meta.join(filename))
                .with_context(|| format!("missing {filename} for {name}"))?;
            ensure!(
                entry.manifest_length == i64::try_from(bytes.len())?,
                "wrong length of {filename}"
            );
            if geometry {
                bytes = crate::geometry::replace_schema(&bytes, &expected)?;
            }
            let manifest = Manifest::parse_avro(&bytes)
                .with_context(|| format!("invalid {filename} for {name}"))?;
            ensure!(
                manifest.metadata().schema().as_ref() == &schema
                    && manifest.metadata().content() == &entry.content,
                "inconsistent manifest schema or content for {name}"
            );
            for item in manifest.entries() {
                ensure!(item.is_alive(), "unexpected removed file in local snapshot");
                let file = item.data_file();
                let rows = file.record_count();
                if index == 0 {
                    ensure!(
                        file.content_type() == DataContentType::Data
                            && file.file_format() == DataFileFormat::Parquet,
                        "unsupported local data file"
                    );
                    let absolute =
                        disk::from_file_url(file.file_path()).context("invalid local data URL")?;
                    let path = disk::slashed(
                        absolute
                            .strip_prefix(&self.root)
                            .context("file outside dataset")?,
                    );
                    check_key(&path)?;
                    ensure!(
                        indices
                            .insert(file.file_path().to_owned(), (indices.len(), rows))
                            .is_none(),
                        "duplicate data file"
                    );
                    let hash = &doc["properties"][format!("fdl.sha256.{}", key(&path))];
                    data.paths.insert(serde_json::to_string(&(
                        &path,
                        hash,
                        rows,
                        file.file_size_in_bytes(),
                    ))?);
                    data.rows = data.rows.checked_add(rows).context("row count overflow")?;
                    if projection.is_some() {
                        let mut f =
                            json!({"path":path,"bytes":file.file_size_in_bytes(),"rows":rows});
                        if hash.is_string() {
                            f["hash"] = hash.clone();
                        }
                        bounds::restore_metrics(file, f.as_object_mut().unwrap());
                        files.push(f);
                    }
                } else {
                    ensure!(
                        file.content_type() == DataContentType::PositionDeletes
                            && file.file_format() == DataFileFormat::Puffin
                            && file.file_path() == format!("{uri}data/deletes.puffin"),
                        "unsupported delete file"
                    );
                    let target = file.referenced_data_file().context("missing DV target")?;
                    let &(i, total) = indices.get(&target).context("unknown DV target")?;
                    if puffin.is_none() {
                        puffin = Some(
                            fs::read(dir.join("data/deletes.puffin"))
                                .context("missing deletion vectors")?,
                        );
                    }
                    let digest = vector(puffin.as_deref().unwrap(), file, total)?;
                    ensure!(
                        deleted.insert(i, rows).is_none(),
                        "duplicate deletion vector"
                    );
                    data.paths.insert(serde_json::to_string(&(target, digest))?);
                    data.rows = data
                        .rows
                        .checked_sub(rows)
                        .context("invalid live row count")?;
                    if projection.is_some() {
                        let id = key(files[i]["path"].as_str().unwrap());
                        let origin = &doc["properties"][format!("fdl.delete-source.{id}")];
                        let mut source: Object = serde_json::from_str(
                            origin.as_str().context("missing delete source")?,
                        )?;
                        check_key(
                            source
                                .get("path")
                                .and_then(Value::as_str)
                                .context("invalid delete source")?,
                        )?;
                        source.insert("rows".into(), json!(rows));
                        files[i]["deletes"] = Value::Object(source);
                    }
                }
            }
        }
        let summary = &snapshot["summary"];
        ensure!(
            summary["total-data-files"] == indices.len().to_string()
                && summary["total-delete-files"].as_str().unwrap_or("0")
                    == deleted.len().to_string(),
            "incomplete Iceberg snapshot for {name}"
        );
        if let Some((out, direct)) = projection {
            *out = files;
            *direct = doc["properties"]["fdl.direct-read"] == "true" && deleted.is_empty();
        }
        Ok(data)
    }
}

fn vector(buf: &[u8], file: &iceberg::spec::DataFile, total: u64) -> Result<String> {
    ensure!(
        buf.starts_with(b"PFA1")
            && buf.ends_with(b"PFA1")
            && buf.len() as u64 == file.file_size_in_bytes(),
        "invalid Puffin file"
    );
    let start = usize::try_from(file.content_offset().context("missing DV offset")?)?;
    let size = usize::try_from(file.content_size_in_bytes().context("missing DV length")?)?;
    let blob = buf
        .get(start..start.checked_add(size).context("DV overflow")?)
        .context("truncated DV")?;
    ensure!(
        size >= 12
            && blob[..4] == u32::try_from(size - 8)?.to_be_bytes()
            && blob[4..8] == [0xd1, 0xd3, 0x39, 0x64]
            && blob[size - 4..] == crc32fast::hash(&blob[4..size - 4]).to_be_bytes(),
        "invalid DV checksum or header"
    );
    let bitmap = roaring::RoaringTreemap::deserialize_from(&blob[8..size - 4])?;
    ensure!(
        bitmap.len() == file.record_count() && bitmap.max().is_none_or(|n| n < total),
        "invalid DV positions"
    );
    Ok(hex::encode(Sha256::digest(blob)))
}
