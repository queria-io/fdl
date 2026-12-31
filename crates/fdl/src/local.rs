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
use futures::{StreamExt, TryStreamExt};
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

pub enum Inputs<'a> {
    Project(Option<&'a Host>),
    Published(&'a Host),
}

pub struct Target<'a> {
    root: PathBuf,
    store: Store,
    inputs: Inputs<'a>,
}

impl Target<'_> {
    pub fn input(&self, path: &str) -> &Store {
        match self.inputs {
            Inputs::Published(host) => &host.store,
            Inputs::Project(Some(host)) if !self.root.join(path).is_file() => &host.store,
            Inputs::Project(_) => &self.store,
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
pub fn annotate(doc: &mut Value, files: &[manifest::DataFile]) -> Result<()> {
    if doc.get("properties").is_none() {
        doc["properties"] = json!({});
    }
    let props = &mut doc["properties"];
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
    snapshot: manifest::Snapshot,
    inputs: Inputs<'_>,
    adopted: Option<&[u8]>,
) -> Result<()> {
    let manifest::Snapshot {
        descriptor: mut m,
        tables,
    } = snapshot;
    let tmp = stage_catalog(project, id, &mut m, &tables, inputs).await?;
    crate::fetch::settle(project, &mut m, id)?;
    crate::descriptions::check_manifest(&Value::Object(m.clone()))?;
    disk::write_json(&tmp.path().join(SOURCE), &Value::Object(m))?;
    // Adoption must preserve the exact bytes already addressed by the host's hash.
    if let Some(bytes) = adopted {
        fs::write(tmp.path().join("published.json"), bytes)?;
    }
    fs::rename(tmp.path(), project.commit_dir(id))?;
    Ok(())
}

async fn stage_catalog(
    project: &Project,
    id: &str,
    m: &mut Object,
    tables: &manifest::Tables,
    inputs: Inputs<'_>,
) -> Result<tempfile::TempDir> {
    let sequence = manifest::commit_ms(id)?;
    ensure!(
        m.get("fdl:commit").and_then(Value::as_str) == Some(id),
        "commit ID mismatch"
    );
    let ns = namespace(m)?;
    let language = manifest::default_language(m).to_owned();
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
        inputs,
    };
    let resources = m
        .get_mut("resources")
        .and_then(Value::as_array_mut)
        .context("missing resources")?;
    for r in resources.iter_mut().filter(|v| manifest::is_table(v)) {
        let obj = r.as_object_mut().unwrap();
        let name = table_name(obj)?;
        let uuid = Uuid::new_v5(&ns, name.as_bytes());
        let files = manifest::scan(tables, name)?;

        // Keep the Iceberg writer out of every caller's async state.
        Box::pin(table::write_table(
            &host,
            sequence,
            obj,
            &language,
            &format!("catalog/{name}"),
            uuid,
            Some(&target),
            files,
        ))
        .await
        .with_context(|| format!("freezing Iceberg table {name}"))?;

        obj.shift_remove("path");
    }
    Ok(tmp)
}

/// A build may restore only the published descriptor and HEAD. Rebuild the
/// missing directory from that exact publication, never from a newer version.
/// Leave an existing catalog alone so partial or corrupt snapshots fail closed.
pub async fn recover_catalog(project: &Project, host: &Host, id: &str) -> Result<()> {
    manifest::commit_ms(id)?;
    let dir = project.commit_dir(id);
    let catalog = dir.join("catalog");
    if catalog.try_exists()? {
        return Ok(());
    }
    let bytes = fs::read(dir.join(SOURCE))?;
    let descriptor = manifest::parse_manifest(&bytes)?;
    if manifest::tables(&descriptor)?
        .iter()
        .all(|table| table.contains_key("fdl:files"))
    {
        return Ok(());
    }
    let versions = crate::versions::version_list(host).await?;
    let listed = crate::versions::Listed::find(&versions, id)?;
    ensure!(!listed.expiring, "commit {id} is expiring");
    let verified = listed.verified(&bytes)?;
    ensure!(
        manifest::dataset_id(&verified).is_some()
            && manifest::dataset_id(&verified) == manifest::dataset_id(&project.source()?),
        "commit {id} has another dataset id"
    );
    let (path, published) = crate::versions::stored_object(&host.store, id)
        .await?
        .with_context(|| format!("missing published manifest for {id}"))?;
    ensure!(
        listed.path == path && published.bytes == bytes,
        "published manifest differs from local commit {id}"
    );
    let mut snapshot = remote(host, verified).await?;
    let tmp = stage_catalog(
        project,
        id,
        &mut snapshot.descriptor,
        &snapshot.tables,
        Inputs::Published(host),
    )
    .await?;
    fs::rename(tmp.path().join("catalog"), catalog)?;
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
    Ok(manifest::normalize_manifest(m))
}

pub fn diff(project: &Project, before: &str, after: &str) -> Result<Vec<diff::Change>> {
    let a = open(project, before)?;
    let b = open(project, after)?;
    ensure!(
        namespace(&a)? == namespace(&b)?,
        "cannot compare different datasets"
    );
    diff::compare(&a, &b)
}

/// Move the old scan out of the resource before comparing or reusing its
/// descriptions. A malformed scan must never look like an empty table to GC.
fn unpack(descriptor: &mut Object) -> Result<manifest::Tables> {
    let mut tables = manifest::Tables::new();
    let resources = descriptor
        .get_mut("resources")
        .and_then(Value::as_array_mut)
        .context("missing resources")?;
    for resource in resources.iter_mut().filter(|v| manifest::is_table(v)) {
        let table = resource.as_object_mut().unwrap();
        let Some(entries) = table.shift_remove("fdl:files") else {
            continue;
        };
        table.shift_remove("path");
        let name = table_name(table)?;
        let files: Vec<manifest::DataFile> = serde_json::from_value(entries)
            .with_context(|| format!("invalid fdl:files for {name}"))?;
        for file in &files {
            check_key(&file.file.path)?;
            if let Some(delete) = &file.deletes {
                check_key(&delete.file.path)?;
                ensure!(delete.deletes.is_none(), "nested deletes for {name}");
            }
        }
        ensure!(
            tables.insert(name.to_owned(), files).is_none(),
            "duplicate table {name}"
        );
    }
    Ok(tables)
}

pub fn open(project: &Project, id: &str) -> Result<manifest::Snapshot> {
    let mut descriptor = description(project, id)?;
    let mut tables = unpack(&mut descriptor)?;
    let reader = Snapshot::new(project, id, &descriptor)?;
    for table in manifest::tables(&descriptor)? {
        if !tables.contains_key(table_name(&table)?) {
            reader.scan(&table, &mut tables)?;
        }
    }
    Ok(manifest::Snapshot { descriptor, tables })
}

/// A new publication has no compatibility fields. Preserve the exact bytes
/// of an existing push only after matching it to the local snapshot.
pub fn distribution(project: &Project, id: &str, existing: Option<&[u8]>) -> Result<Vec<u8>> {
    manifest::commit_ms(id)?;
    let dir = project.commit_dir(id);
    let bytes = fs::read(dir.join(SOURCE))?;
    let has_catalog = dir.join("catalog").try_exists()?;
    if let Some(remote) = existing
        && remote != bytes
        && has_catalog
    {
        if dir.join("published.json").try_exists()?
            && fs::read(dir.join("published.json"))? == remote
        {
            return Ok(remote.to_vec());
        }
        // A previous CLI may have published the same snapshot with legacy fields.
        let mut descriptor = manifest::parse_manifest(remote)?;
        let tables = unpack(&mut descriptor)?;
        if !tables.is_empty() {
            let local = open(project, id)?;
            if descriptor == local.descriptor
                && serde_json::to_value(tables)? == serde_json::to_value(local.tables)?
            {
                return Ok(remote.to_vec());
            }
        }
    }
    // Without a local catalog the original bytes are authoritative. The
    // only other valid representation is our own normalized distribution.
    if existing != Some(bytes.as_slice()) && !has_catalog {
        let snapshot = open(project, id)?;
        return Ok(serde_json::to_vec_pretty(&snapshot.descriptor)?);
    }
    Ok(bytes)
}

pub async fn remote(host: &Host, descriptor: Object) -> Result<manifest::Snapshot> {
    load(&host.url, descriptor, async |key| {
        Ok(host.store.read(key).await?.map(|o| o.bytes))
    })
    .await
}

/// Read only fixed keys under the selected commit. Validate every embedded URI
/// before accepting any file reference, without dereferencing arbitrary URLs.
pub async fn load(
    base: &str,
    mut descriptor: Object,
    fetch: impl AsyncFn(&str) -> Result<Option<Vec<u8>>>,
) -> Result<manifest::Snapshot> {
    let mut tables = unpack(&mut descriptor)?;
    let id = descriptor
        .get("fdl:commit")
        .and_then(Value::as_str)
        .context("missing commit ID")?;
    let ns = namespace(&descriptor)?;
    let sequence = manifest::commit_ms(id)?;
    let language = manifest::default_language(&descriptor);
    let mut pending = Vec::new();
    for table in manifest::tables(&descriptor)? {
        if !tables.contains_key(table_name(&table)?) {
            pending.push(table);
        }
    }
    let reads = pending.iter().map(async |table| {
        let name = table_name(table)?;
        let prefix = format!(
            "{}{}/",
            manifest::catalog_dir(id),
            manifest::qualified(name)
        );
        // The joins retain several potentially large storage futures at once.
        // Box each read so their combined size does not propagate up to the CLI.
        let get = async |rel: &'static str| -> Result<(&'static str, Vec<u8>)> {
            let key = format!("{prefix}{rel}");
            let bytes = Box::pin(fetch(&key))
                .await?
                .with_context(|| format!("missing Iceberg metadata {key}"))?;
            Ok((rel, bytes))
        };
        let qualified = manifest::qualified(name);
        let (namespace, identifier) = qualified.split_once('.').context("invalid table name")?;
        let response_key = format!("rest/{id}/v1/namespaces/{namespace}/tables/{identifier}");
        let (metadata, list, data, response) = futures::try_join!(
            get("metadata/v1.metadata.json"),
            get("metadata/snap-1.avro"),
            get("metadata/data.avro"),
            Box::pin(fetch(&response_key))
        )?;
        let doc: Value = serde_json::from_slice(&metadata.1)?;
        let response: Value =
            serde_json::from_slice(&response.with_context(|| format!("missing {response_key}"))?)?;
        ensure!(
            response["metadata-location"] == format!("{base}{prefix}metadata/v1.metadata.json")
                && response["metadata"] == doc,
            "inconsistent Iceberg REST response at {response_key}"
        );
        let deletes = doc["snapshots"][0]["summary"]
            .get("total-delete-files")
            .is_some();
        let mut objects = HashMap::from([metadata, list, data]);
        if deletes {
            let (manifest, puffin) =
                futures::try_join!(get("metadata/deletes.avro"), get("data/deletes.puffin"))?;
            objects.extend([manifest, puffin]);
        }
        let reader = Snapshot {
            dir: PathBuf::new(),
            ns,
            sequence,
            language: language.to_owned(),
            remote: Some(Remote {
                base: base.to_owned(),
                uri: format!("{base}{prefix}"),
                objects,
            }),
        };
        let mut result = manifest::Tables::new();
        reader
            .scan(table, &mut result)
            .with_context(|| format!("reading Iceberg snapshot {prefix}"))?;
        anyhow::Ok(result)
    });
    // Four tables with four reads each cap the in-flight requests at 16.
    let scans: Vec<_> = futures::stream::iter(reads)
        .buffered(4)
        .try_collect()
        .await?;
    for scan in scans {
        for (name, files) in scan {
            ensure!(tables.insert(name, files).is_none(), "duplicate table");
        }
    }
    Ok(manifest::Snapshot { descriptor, tables })
}

struct Remote {
    base: String,
    uri: String,
    objects: HashMap<&'static str, Vec<u8>>,
}

struct Snapshot {
    remote: Option<Remote>,
    dir: PathBuf,
    ns: Uuid,
    sequence: i64,
    language: String,
}

impl Snapshot {
    fn new(project: &Project, id: &str, m: &Object) -> Result<Self> {
        Ok(Self {
            remote: None,
            dir: project.commit_dir(id).canonicalize()?,
            ns: namespace(m)?,
            sequence: manifest::commit_ms(id)?,
            language: manifest::default_language(m).to_owned(),
        })
    }

    fn scan(&self, table: &Object, tables: &mut manifest::Tables) -> Result<()> {
        let name = table_name(table)?;
        let dir = self.dir.join("catalog").join(name);
        let read = |key: &str| -> Result<Vec<u8>> {
            match &self.remote {
                Some(remote) => remote
                    .objects
                    .get(key)
                    .cloned()
                    .with_context(|| format!("missing {key}")),
                None => Ok(fs::read(dir.join(key))?),
            }
        };
        let doc: Value = serde_json::from_slice(&read("metadata/v1.metadata.json")?)?;
        // A local commit records absolute file URLs. Validate their original
        // common root but only open metadata under the current project.
        let mut original = PathBuf::new();
        let location = match &self.remote {
            Some(remote) => remote.uri.clone(),
            None => {
                let saved = doc["location"].as_str().context("missing table location")?;
                let path = disk::from_file_url(saved).context("invalid local table URL")?;
                let root = path.ancestors().nth(5).context("missing dataset root")?;
                let id = self.dir.file_name().context("missing commit directory")?;
                ensure!(
                    root.is_absolute()
                        && path
                            == root
                                .join(STATE_DIR)
                                .join("commits")
                                .join(id)
                                .join("catalog")
                                .join(name),
                    "invalid local table location for {name}"
                );
                original = root.to_owned();
                format!("{saved}/")
            }
        };
        let uri = location.as_str();
        ensure!(
            doc["snapshots"].as_array().is_some_and(|v| v.len() == 1)
                && doc["schemas"].as_array().is_some_and(|v| v.len() == 1),
            "unsupported snapshot history for {name}"
        );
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
        let mut types = BTreeMap::new();
        for field in actual["fields"].as_array_mut().context("missing fields")? {
            if field["type"]
                .as_str()
                .is_some_and(|v| v.starts_with("geometry("))
            {
                types.insert(
                    field["id"].as_i64().context("missing geometry field ID")?,
                    field["type"].as_str().unwrap().to_owned(),
                );
                field["type"] = json!("binary");
            }
        }
        ensure!(
            actual == expected && doc["current-schema-id"] == actual["schema-id"],
            "schema mismatch for {name}"
        );
        let geometry = (!types.is_empty()).then(|| std::sync::Arc::new(types));
        let list = ManifestList::parse_with_version(
            &read("metadata/snap-1.avro").context("missing Iceberg manifest list")?,
            FormatVersion::V3,
        )?;
        let mut total_rows = 0u64;
        let mut files: Vec<manifest::DataFile> = vec![];
        let mut indices = HashMap::new();
        let mut deleted = BTreeMap::new();
        let mut puffin = None;
        let manifests = list.entries();
        ensure!(
            matches!(manifests.len(), 1 | 2),
            "unexpected manifest count for {name}"
        );
        for (index, entry) in manifests.iter().enumerate() {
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
            let mut bytes = read(&format!("metadata/{filename}"))
                .with_context(|| format!("missing {filename} for {name}"))?;
            ensure!(
                entry.manifest_length == i64::try_from(bytes.len())?,
                "wrong length of {filename}"
            );
            if geometry.is_some() {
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
                    let path = if let Some(remote) = &self.remote {
                        file.file_path()
                            .strip_prefix(&remote.base)
                            .context("file outside dataset")?
                            .to_owned()
                    } else {
                        let absolute = disk::from_file_url(file.file_path())
                            .context("invalid local data URL")?;
                        disk::slashed(
                            absolute
                                .strip_prefix(&original)
                                .context("file outside dataset")?,
                        )
                    };
                    check_key(&path)?;
                    ensure!(
                        indices
                            .insert(file.file_path().to_owned(), (indices.len(), rows))
                            .is_none(),
                        "duplicate data file"
                    );
                    let hash = &doc["properties"][format!("fdl.sha256.{}", key(&path))];
                    total_rows = total_rows.checked_add(rows).context("row count overflow")?;
                    let mut metrics = Object::new();
                    bounds::restore_metrics(file, &mut metrics);
                    files.push(manifest::DataFile {
                        file: manifest::StoredFile {
                            path,
                            bytes: Some(file.file_size_in_bytes()),
                            hash: hash.as_str().map(String::from),
                            mediatype: None,
                        },
                        rows: Some(rows),
                        nulls: metrics
                            .remove("nulls")
                            .and_then(|v| v.as_object().cloned())
                            .unwrap_or_default(),
                        lower: metrics.remove("lower"),
                        upper: metrics.remove("upper"),
                        deletes: None,
                        geometry: geometry.clone(),
                        vector: None,
                    });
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
                        puffin =
                            Some(read("data/deletes.puffin").context("missing deletion vectors")?);
                    }
                    let blob = vector(puffin.as_deref().unwrap(), file, total)?;
                    ensure!(
                        deleted.insert(i, rows).is_none(),
                        "duplicate deletion vector"
                    );
                    let id = key(&files[i].file.path);
                    let origin = &doc["properties"][format!("fdl.delete-source.{id}")];
                    let source: manifest::StoredFile =
                        serde_json::from_str(origin.as_str().context("missing delete source")?)?;
                    check_key(&source.path)?;
                    source.bytes()?;
                    files[i].deletes = Some(Box::new(manifest::DataFile {
                        file: source,
                        rows: Some(rows),
                        nulls: Map::new(),
                        lower: None,
                        upper: None,
                        deletes: None,
                        geometry: None,
                        vector: None,
                    }));
                    files[i].vector = Some(blob.into());
                }
            }
        }
        let summary = &snapshot["summary"];
        let removed = deleted.values().sum::<u64>();
        ensure!(
            summary["total-records"].as_str().unwrap_or_default() == total_rows.to_string()
                && summary["total-position-deletes"].as_str().unwrap_or("0") == removed.to_string()
                && summary["total-data-files"].as_str().unwrap_or_default()
                    == indices.len().to_string()
                && summary["total-delete-files"].as_str().unwrap_or("0")
                    == deleted.len().to_string(),
            "incomplete Iceberg snapshot for {name}"
        );
        ensure!(
            tables.insert(name.to_owned(), files).is_none(),
            "duplicate table {name}"
        );
        Ok(())
    }
}

fn vector<'a>(buf: &'a [u8], file: &iceberg::spec::DataFile, total: u64) -> Result<&'a [u8]> {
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
    Ok(blob)
}
