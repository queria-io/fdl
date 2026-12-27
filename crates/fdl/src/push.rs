//! `fdl push`: copy a commit to a host and write Iceberg metadata with the host's URL.

use crate::checksum;
use crate::fetch::KEPT;
use crate::package::{self, Project, SOURCE};
use crate::profile;
use crate::publish::Listed;
use crate::store::{Store, check_key};
use crate::withdraw::WITHDRAWN;
use anyhow::{Context, Result, bail};
use futures::{StreamExt, TryStreamExt};
use iceberg::io::FileIO;
use iceberg::puffin::{
    Blob, CREATED_BY_PROPERTY, CompressionCodec, DELETION_VECTOR_V1, PuffinWriter,
};
use iceberg::spec::{
    DataContentType, DataFileBuilder, DataFileFormat, Datum, FormatVersion, ListType,
    ManifestListWriter, ManifestWriterBuilder, MapType, NestedField, Operation, PartitionSpec,
    PrimitiveType, Schema, Snapshot, SortOrder, StructType, Summary, TableMetadataBuilder, Type,
};
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::Path;
use std::sync::Arc;

/// The Iceberg files of a table. The last one makes the table readable.
const METADATA: [&str; 5] = [
    "metadata/data.avro",
    "data/deletes.puffin",
    "metadata/deletes.avro",
    "metadata/snap-1.avro",
    "metadata/v1.metadata.json",
];

/// Where a host is served from (`url`) and where FDL writes its files (`store`).
pub struct Host {
    pub name: String,
    pub url: String,
    pub store: Store,
}

/// Read a host from `fdl:publish` in the source datapackage.json.
/// Without a name, the only host or the one named `default` is used.
pub fn host(project: &Project, name: Option<&str>) -> Result<Host> {
    let source = project.source()?;
    let (name, config) = config(&source, name)?;
    if config.get("dir").is_some() {
        bail!("host {name:?}: rename `dir` to `store` in fdl:publish");
    }
    let store = config
        .get("store")
        .and_then(Value::as_str)
        .context("host needs a `store` to write to")?;
    Ok(Host {
        name: name.to_string(),
        url: address(config)?,
        store: Store::open(&project.root, store)?,
    })
}

/// Where `fdl serve` answers unless the host has another URL.
const LOCAL_URL: &str = "http://localhost:8000/";

/// `fdl host add`: name a host in the source datapackage.json. Returns its URL.
pub fn add_host(project: &Project, name: &str, url: Option<&str>, store: &str) -> Result<String> {
    package::check_name(name)?;
    crate::store::check_location(store)?;
    let url = match url {
        Some(url) => root(url)?,
        None if store.contains("://") => {
            bail!("say where readers get the files, with --url https://...")
        }
        None => LOCAL_URL.to_owned(),
    };
    let mut source = project.source()?;
    let hosts = source.entry("fdl:publish").or_insert_with(|| json!({}));
    let hosts = hosts
        .as_object_mut()
        .context("\"fdl:publish\" in datapackage.json must be an object")?;
    if hosts.contains_key(name) {
        bail!(
            "host {name:?} is already in \"fdl:publish\" of datapackage.json: edit it there, or add another one with --name"
        );
    }
    hosts.insert(name.into(), json!({"url": url, "store": store}));
    project.write_source(&source)?;
    Ok(url)
}

/// Name, URL and store of each host.
pub fn hosts(project: &Project) -> Result<Vec<(String, String, String)>> {
    let source = project.source()?;
    let hosts = source.get("fdl:publish").and_then(Value::as_object);
    let text = |host: &Value, key: &str| host[key].as_str().unwrap_or("-").to_owned();
    let hosts = hosts.into_iter().flatten();
    Ok(hosts
        .map(|(name, host)| (name.clone(), text(host, "url"), text(host, "store")))
        .collect())
}

/// Where readers find the host that a command without a name takes, if one is clear.
pub fn default_url(source: &Map<String, Value>) -> Option<String> {
    address(config(source, None).ok()?.1).ok()
}

fn config<'a>(
    source: &'a Map<String, Value>,
    name: Option<&'a str>,
) -> Result<(&'a str, &'a Value)> {
    let hosts = source
        .get("fdl:publish")
        .and_then(Value::as_object)
        .context("no hosts: add one with `fdl host add <FOLDER>`")?;
    Ok(match name {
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
    })
}

fn address(config: &Value) -> Result<String> {
    let url = config
        .get("url")
        .and_then(Value::as_str)
        .context("host needs a \"url\"")?;
    root(url).context("invalid host url")
}

/// The URL of a dataset, with a slash at the end.
pub fn root(url: &str) -> Result<String> {
    if !(url.starts_with("https://") || url.starts_with("http://") || url.starts_with("file://")) {
        bail!("the URL must start with https://, http:// or file://");
    }
    Ok(if url.ends_with('/') {
        url.to_string()
    } else {
        format!("{url}/")
    })
}

/// Whether the host has the manifest of a commit, which push writes last.
pub async fn is_pushed(host: &Host, id: &str) -> Result<bool> {
    uuid::Uuid::parse_str(id).context("invalid commit ID")?;
    Ok(host.store.read(&manifest_name(id)).await?.is_some())
}

pub async fn push(project: &Project, host: &Host, id: &str) -> Result<()> {
    let sequence = package::commit_ms(id).context("invalid commit ID")?;
    let bytes = fs::read(project.commit_dir(id).join(SOURCE))
        .with_context(|| format!("commit {id} not found"))?;
    let target = manifest_name(id);
    let verify = |remote: &[u8]| -> Result<()> {
        if Sha256::digest(remote) != Sha256::digest(&bytes) {
            bail!(
                "commit {id} on host {} differs from the local commit",
                host.name
            );
        }
        Ok(())
    };
    let existing = host.store.read(&target).await?;
    if let Some(object) = &existing {
        let remote: Value = serde_json::from_slice(&object.bytes)?;
        if let Some(reason) = remote.get(WITHDRAWN) {
            bail!(
                "commit {id} was withdrawn from host {}: {reason}",
                host.name
            );
        }
        verify(&object.bytes)?;
    }
    let manifest: Map<String, Value> = serde_json::from_slice(&bytes)?;
    let namespace = manifest
        .get("fdl:id")
        .and_then(Value::as_str)
        .context("missing fdl:id")
        .and_then(|v| uuid::Uuid::parse_str(v).context("invalid fdl:id"))?;
    let resources = package::tables(&manifest)?;
    crate::withdraw::check(&host.store, &manifest).await?;
    // Reading every file of a large dataset on each push would take long, so
    // the contents of files that an earlier push checked are not read again.
    let checked = if existing.is_some() {
        package::hashes(&manifest)?
    } else {
        let mut checked = published_hashes(host).await?;
        if let Some(parent) = manifest.get("fdl:parent").and_then(Value::as_str)
            && let Some(parent) = crate::fetch::pushed_manifest(host, parent).await?
        {
            checked.extend(package::hashes(&parent)?);
        }
        checked
    };
    // A repeated push brings back files that went missing.
    let checked = &checked;
    let mut entries = Vec::new();
    for resource in &resources {
        for file in with_deletes(&files(resource)?) {
            let path = file["path"].as_str().unwrap_or_default();
            entries.push((file.clone(), project.root.join(path)));
        }
        if let Some(profile) = resource.get(profile::PROFILE).and_then(Value::as_object) {
            let path = profile["path"].as_str().unwrap_or_default();
            entries.push((profile.clone(), profile::local(project, path)));
        }
    }
    // Tables with the same content share a profile.
    let mut seen = HashSet::new();
    entries.retain(|(file, _)| seen.insert(file["path"].clone()));
    let placed = entries
        .iter()
        .map(async |(file, local)| place(host, file, local, checked).await);
    let placed = futures::stream::iter(placed).buffer_unordered(8);
    placed.try_collect::<()>().await?;
    let mut documents = package::documents(&manifest)?;
    // Documents with the same content share a file.
    let mut seen = HashSet::new();
    documents.retain(|d| seen.insert(d["path"].clone()));
    let assets = &crate::assets::local(project)?;
    let placed = documents.iter().map(async |document| {
        let path = document["path"].as_str().unwrap_or_default();
        let local = match assets.get(path) {
            Some(local) if crate::assets::is_asset(document) => local.clone(),
            _ => crate::documents::local(project, path),
        };
        place(host, document, &local, checked).await
    });
    let placed = futures::stream::iter(placed).buffer_unordered(8);
    placed.try_collect::<()>().await?;
    if let Some(kept) = manifest.get(KEPT).and_then(Value::as_object) {
        let path = kept["path"].as_str().unwrap_or_default();
        place(host, kept, &crate::fetch::local(project, path), checked).await?;
    }
    // A repeated push can fill in a catalog that an interrupted push left out.
    let write_catalog = {
        let keys = crate::rest::keys(&host.store, id, &resources)?;
        let keys = keys.into_iter().map(|key| (key, None)).collect();
        !absent(&host.store, keys).await?.is_empty()
    };
    let mut catalog = crate::rest::Catalog::default();
    let language = manifest
        .get("language")
        .and_then(Value::as_str)
        .unwrap_or("und");
    let written = resources.iter().map(async |resource| {
        let name = resource
            .get("name")
            .and_then(Value::as_str)
            .context("resource without name")?;
        let qualified = crate::descriptions::qualified(name);
        let uuid = uuid::Uuid::new_v5(&namespace, qualified.as_bytes());
        let table = format!("{}{qualified}", catalog_dir(id));
        let keys = table_keys(&table, resource)?;
        let metadata = if absent(&host.store, keys).await?.is_empty() {
            verify_table(host, &table, uuid, sequence).await?
        } else {
            write_table(host, sequence, resource, language, &table, uuid).await?
        };
        let location = format!("{}{table}/metadata/v1.metadata.json", host.url);
        anyhow::Ok((qualified, location, metadata))
    });
    let written: Vec<_> = futures::stream::iter(written)
        .buffered(8)
        .try_collect()
        .await?;
    if write_catalog {
        for (qualified, location, metadata) in written {
            catalog.add(&qualified, location, metadata)?;
        }
    }
    if write_catalog {
        catalog.write(&host.store, id).await?;
    }
    if existing.is_some() {
        return crate::fetch::pushed(project, host, id, &manifest).await;
    }
    // Only the final conditional PUT makes the commit discoverable.
    if !host.store.create(&target, bytes.clone()).await? {
        let winner = host
            .store
            .read(&target)
            .await?
            .context("manifest missing after concurrent push")?;
        verify(&winner.bytes)?;
    }
    crate::fetch::pushed(project, host, id, &manifest).await
}

/// The hashes of the files of the latest version.
async fn published_hashes(host: &Host) -> Result<HashMap<String, String>> {
    let Some(list) = host.store.read(SOURCE).await? else {
        return Ok(HashMap::new());
    };
    let list = crate::publish::parse_list(&list.bytes)?;
    let versions = Listed::read(&list)?;
    package::hashes(&Listed::latest(&versions)?.manifest(host).await?)
}

/// The files that readers of a commit need and the host lacks.
pub async fn missing(host: &Host, id: &str, manifest: &Map<String, Value>) -> Result<Vec<String>> {
    // Path, and size if the manifest says.
    let mut needed = Vec::new();
    for resource in package::tables(manifest)? {
        let profile = resource.get(profile::PROFILE).and_then(Value::as_object);
        for file in with_deletes(&files(&resource)?).chain(profile) {
            let path = file["path"].as_str().context("file entry without path")?;
            needed.push((path.to_owned(), file["bytes"].as_u64()));
        }
        let name = resource["name"].as_str().context("resource without name")?;
        let table = format!(
            "{}{}",
            catalog_dir(id),
            crate::descriptions::qualified(name)
        );
        needed.extend(table_keys(&table, &resource)?);
    }
    for document in package::documents(manifest)? {
        let path = document["path"].as_str().context("document without path")?;
        needed.push((path.to_owned(), document["bytes"].as_u64()));
    }
    if let Some(kept) = manifest.get(KEPT) {
        let path = kept["path"].as_str().context("catalog without path")?;
        needed.push((path.to_owned(), kept["bytes"].as_u64()));
    }
    let keys = crate::rest::keys(&host.store, id, &package::tables(manifest)?)?;
    needed.extend(keys.into_iter().map(|key| (key, None)));
    absent(&host.store, needed).await
}

/// The Iceberg files of a table, in the order they are written.
fn table_keys(table: &str, resource: &Map<String, Value>) -> Result<Vec<(String, Option<u64>)>> {
    let deletes = files(resource)?.iter().any(|f| f.contains_key("deletes"));
    let names = METADATA
        .iter()
        .filter(|name| deletes || !name.contains("deletes"));
    Ok(names
        .map(|name| (format!("{table}/{name}"), None))
        .collect())
}

/// Which of these keys the store lacks or holds with another size.
pub async fn absent(store: &Store, keys: Vec<(String, Option<u64>)>) -> Result<Vec<String>> {
    let checks = keys.into_iter().map(async |(path, bytes)| {
        let found = store.matches(&path, None, bytes.unwrap_or(0)).await?;
        let ok = found.is_some_and(|same| same || bytes.is_none());
        anyhow::Ok((!ok).then_some(path))
    });
    let checked: Vec<_> = futures::stream::iter(checks)
        .buffered(16)
        .try_collect()
        .await?;
    Ok(checked.into_iter().flatten().collect())
}

/// Reuse existing objects only if they agree with the frozen file entry. For
/// files whose hash is in `checked`, the size is enough.
pub async fn place(
    host: &Host,
    file: &Map<String, Value>,
    local: &Path,
    checked: &HashMap<String, String>,
) -> Result<()> {
    let path = file
        .get("path")
        .and_then(Value::as_str)
        .context("file entry without path")?;
    let bytes = file
        .get("bytes")
        .and_then(Value::as_u64)
        .context("file entry without bytes")?;
    let hash = file.get("hash").and_then(Value::as_str);
    // Servers check the kept catalog too, whose hash is only in the manifest.
    let kept = path.starts_with("commits/") && path.ends_with(".db");
    let kept = hash
        .filter(|_| kept)
        .and_then(|h| h.strip_prefix("sha256:"));
    if let (Store::S3(op), Some(name)) = (&host.store, checksum::named(path).or(kept)) {
        match checksum::recorded(op, path).await? {
            Some(found) if found == name => return Ok(()),
            Some(_) => bail!(
                "{path} already exists on host {} with different content",
                host.name
            ),
            // Without a checksum it is sent again, so that the store has one.
            None if local.try_exists()? => {
                if package::sha256_file(local)? != name {
                    bail!("{path} in the dataset differs from the commit");
                }
                let mediatype = file.get("mediatype").and_then(Value::as_str);
                return checksum::upload(op, path, local, name, mediatype).await;
            }
            None => {}
        }
    }
    let unread = hash.filter(|h| checked.get(path).is_none_or(|known| known != h));
    let mut existing = host.store.matches(path, unread, bytes).await?;
    if existing.is_none() {
        if !local.try_exists()? {
            bail!("{path} is neither on host {} nor in the dataset", host.name);
        }
        let valid = match hash {
            Some(h) => format!("sha256:{}", package::sha256_file(local)?) == h,
            None => fs::metadata(local)?.len() == bytes,
        };
        if !valid {
            bail!("{path} in the dataset differs from the commit");
        }
        let mediatype = file.get("mediatype").and_then(Value::as_str);
        if host.store.upload(path, local, mediatype).await? {
            return Ok(());
        }
        // Another writer created the key after our initial existence check.
        existing = host.store.matches(path, hash, bytes).await?;
    }
    if existing == Some(true) {
        return Ok(());
    }
    bail!(
        "{path} already exists on host {} with different content",
        host.name
    )
}

pub fn files(resource: &Map<String, Value>) -> Result<Vec<Map<String, Value>>> {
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

/// Data files and the files that list their deleted rows.
pub fn with_deletes(files: &[Map<String, Value>]) -> impl Iterator<Item = &Map<String, Value>> {
    files.iter().flat_map(|file| {
        let deletes = file.get("deletes").and_then(Value::as_object);
        std::iter::once(file).chain(deletes)
    })
}

/// Where a commit manifest is written on a host. Paths in it are relative to
/// the dataset root.
pub fn manifest_name(id: &str) -> String {
    format!("commits/{id}.json")
}

/// Where a commit's Iceberg metadata is written on a host.
pub fn catalog_dir(id: &str) -> String {
    format!("catalog/{id}/")
}

async fn write_table(
    host: &Host,
    sequence: i64,
    resource: &Map<String, Value>,
    language: &str,
    table: &str,
    table_uuid: uuid::Uuid,
) -> Result<Value> {
    check_key(table)?;
    // Iceberg's filesystem writer stages one table at a time. Only public
    // URLs enter the manifests, regardless of the destination backend.
    let staging = tempfile::tempdir()?;
    let local = |rel: &str| staging.path().join(rel).display().to_string();
    let public = |rel: &str| format!("{}{table}/{rel}", host.url);
    fs::create_dir_all(local("metadata"))?;

    let schema = schema(resource, language)?;
    let data_files = files(resource)?;
    let geometry = crate::geometry::Geometry::resolve(&schema, resource, &host.store, &data_files)
        .await
        .with_context(|| format!("resolving geometry for {table}"))?;
    let spec = PartitionSpec::unpartition_spec();
    let io = FileIO::new_with_fs();
    let snapshot_id = sequence;

    let mut manifest = ManifestWriterBuilder::new(
        io.new_output(local("metadata/data.avro"))?,
        Some(snapshot_id),
        Arc::new(schema.clone()),
        spec.clone(),
    )
    .build_v3_data();
    let mut total_rows = 0u64;
    let mut total_bytes = 0u64;
    for file in &data_files {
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
        // Null counts of top-level columns; their value counts are the file's rows.
        let nulls: HashMap<i32, u64> = file
            .get("nulls")
            .and_then(Value::as_object)
            .map(|counts| {
                counts
                    .iter()
                    .filter_map(|(id, n)| {
                        let id: i32 = id.parse().ok()?;
                        let n = n.as_u64().filter(|n| *n <= rows)?;
                        schema
                            .field_by_id(id)?
                            .field_type
                            .is_primitive()
                            .then_some((id, n))
                    })
                    .collect()
            })
            .unwrap_or_default();
        total_bytes += bytes;
        let data = DataFileBuilder::default()
            .file_path(format!("{}{path}", host.url))
            .file_format(DataFileFormat::Parquet)
            .content(DataContentType::Data)
            .record_count(rows)
            .file_size_in_bytes(bytes)
            .partition_spec_id(0)
            .lower_bounds(bounds(&schema, file.get("lower"), false))
            .upper_bounds(bounds(&schema, file.get("upper"), true))
            .null_value_counts(nulls.clone())
            .value_counts(nulls.keys().map(|id| (*id, rows)).collect())
            .build()?;
        manifest.add_file(data, sequence)?;
    }
    let mut entry = manifest.write_manifest_file().await?;
    entry.manifest_path = public("metadata/data.avro");
    geometry.patch_manifest(&local("metadata/data.avro"), &mut entry.manifest_length)?;
    let mut manifests = vec![entry];

    // Deleted rows become deletion vectors in one Puffin file per table.
    // The vectors name data files by URL, so they are generated for each host.
    let deletes: Vec<(String, Map<String, Value>)> = data_files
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
        fs::create_dir_all(local("data"))?;
        let output = io.new_output(local(puffin))?;
        let mut writer = PuffinWriter::new(
            &output,
            HashMap::from([(
                // Without the version: pushing a commit again has to write the same bytes.
                CREATED_BY_PROPERTY.to_string(),
                "fdl".to_string(),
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
            let object = host.store.read(path).await?;
            let object = object.with_context(|| format!("missing {path}"))?;
            let file = staging.path().join("positions.parquet");
            fs::write(&file, object.bytes)?;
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
                        // Puffin v1 requires -1 here. The Iceberg manifest carries the sequence.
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
            manifest.add_file(vector, sequence)?;
        }
        let mut entry = manifest.write_manifest_file().await?;
        entry.manifest_path = public("metadata/deletes.avro");
        geometry.patch_manifest(&local("metadata/deletes.avro"), &mut entry.manifest_length)?;
        manifests.push(entry);
    }

    let mut list = ManifestListWriter::v3(
        io.new_output(local("metadata/snap-1.avro"))?
            .writer()
            .await?,
        snapshot_id,
        None,
        sequence,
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
        .with_sequence_number(sequence)
        .with_schema_id(0)
        .with_timestamp_ms(sequence)
        .with_manifest_list(public("metadata/snap-1.avro"))
        .with_row_range(0, total_rows)
        .with_summary(Summary {
            operation: Operation::Append,
            additional_properties: summary,
        })
        .build();
    let last_id = schema.highest_field_id();
    let metadata = TableMetadataBuilder::new(
        schema,
        spec,
        SortOrder::unsorted_order(),
        format!("{}{table}", host.url),
        FormatVersion::V3,
        // Iceberg has no field for it. Engines keep table comments here.
        text(&Value::Object(resource.clone()), language)
            .map(|text| ("comment".to_string(), text))
            .into_iter()
            .collect(),
    )?
    .assign_uuid(table_uuid)
    .set_branch_snapshot(snapshot, "main")?
    .build()?
    .metadata;
    let mut document = serde_json::to_value(&metadata)?;
    geometry.apply(&mut document, last_id);
    // Dependencies first. Concurrent pushes of this commit may have already
    // installed a complete object. Never overwrite it beneath a reader.
    for rel in &METADATA[..4] {
        let file = staging.path().join(rel);
        if file.try_exists()? {
            let key = format!("{table}/{rel}");
            if !host.store.upload(&key, &file, None).await?
                && host
                    .store
                    .matches(&key, None, file.metadata()?.len())
                    .await?
                    != Some(true)
            {
                bail!("missing or conflicting Iceberg object after concurrent push: {key}");
            }
        }
    }
    let key = format!("{table}/metadata/v1.metadata.json");
    if !host
        .store
        .create(&key, serde_json::to_vec(&document)?)
        .await?
    {
        return verify_table(host, table, table_uuid, sequence).await;
    }
    Ok(document)
}

async fn verify_table(host: &Host, table: &str, uuid: uuid::Uuid, sequence: i64) -> Result<Value> {
    let key = format!("{table}/metadata/v1.metadata.json");
    let existing = host
        .store
        .read(&key)
        .await?
        .with_context(|| format!("missing Iceberg metadata for {table}"))?;
    let current: Value = serde_json::from_slice(&existing.bytes)?;
    if current["location"] != format!("{}{table}", host.url)
        || current["table-uuid"] != uuid.to_string()
        || current["current-snapshot-id"] != sequence
        || current["last-sequence-number"] != sequence
        || current["snapshots"][0]["snapshot-id"] != sequence
        || current["snapshots"][0]["sequence-number"] != sequence
    {
        bail!("conflicting Iceberg metadata for {table}");
    }
    Ok(current)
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

/// Column bounds of a data file, by field ID. A bound that does not convert
/// exactly to the column's Iceberg type is left out: a reader then reads the file.
/// `upper` says which side the values bound.
fn bounds(schema: &Schema, values: Option<&Value>, upper: bool) -> HashMap<i32, Datum> {
    let Some(values) = values.and_then(Value::as_object) else {
        return HashMap::new();
    };
    values
        .iter()
        .filter_map(|(id, value)| {
            let id: i32 = id.parse().ok()?;
            let text = value.as_str()?;
            let Type::Primitive(kind) = schema.field_by_id(id)?.field_type.as_ref() else {
                return None;
            };
            let datum = match kind {
                PrimitiveType::Boolean => Datum::bool(match text {
                    "0" | "false" => false,
                    "1" | "true" => true,
                    _ => return None,
                }),
                PrimitiveType::Int => Datum::int(i32::try_from(text.parse::<i64>().ok()?).ok()?),
                PrimitiveType::Long => Datum::long(text.parse::<i64>().ok()?),
                // DuckLake writes 0.0 for a file that also holds -0.0, which
                // Iceberg orders first: widen a zero bound to cover both.
                PrimitiveType::Float => {
                    let v = finite(text.parse::<f32>().ok()?)?;
                    Datum::float(if v == 0.0 {
                        if upper { 0.0 } else { -0.0 }
                    } else {
                        v
                    })
                }
                PrimitiveType::Double => {
                    let v = finite(text.parse::<f64>().ok()?)?;
                    Datum::double(if v == 0.0 {
                        if upper { 0.0 } else { -0.0 }
                    } else {
                        v
                    })
                }
                PrimitiveType::String => Datum::string(text),
                _ => return None,
            };
            Some((id, datum))
        })
        .collect()
}

fn finite<T: Into<f64> + Copy>(value: T) -> Option<T> {
    value.into().is_finite().then_some(value)
}

/// The title and description in one string, since Iceberg has no translations:
/// in the dataset's language, or else in the first one there is.
fn text(described: &Value, language: &str) -> Option<String> {
    let pick = |key: &str| {
        let texts = described.get(key)?.as_object()?;
        let text = texts.get(language).or_else(|| texts.values().next())?;
        text.as_str()
    };
    let parts: Vec<_> = [pick("title"), pick("description")]
        .into_iter()
        .flatten()
        .collect();
    (!parts.is_empty()).then(|| parts.join("\n"))
}

fn schema(resource: &Map<String, Value>, language: &str) -> Result<Schema> {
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
        let field_type = field_type(f).with_context(|| format!("field {name:?}"))?;
        let mut field = NestedField::optional(id as i32, name, field_type);
        field.doc = text(f, language);
        nested.push(Arc::new(field));
    }
    Ok(Schema::builder().with_fields(nested).build()?)
}

/// The Iceberg type of a field, or of a node inside a nested one.
fn field_type(node: &Value) -> Result<Type> {
    let child = |key: &str| -> Result<(i32, Type)> {
        let child = node.get(key).with_context(|| format!("no {key}"))?;
        Ok((field_id(child)?, field_type(child)?))
    };
    let kind = node["fdl:type"].as_str().context("no fdl:type")?;
    Ok(match kind {
        "list" => {
            let (id, element) = child("fdl:element")?;
            let element = NestedField::list_element(id, element, false);
            Type::List(ListType::new(Arc::new(element)))
        }
        "map" => {
            let ((key_id, key), (value_id, value)) = (child("fdl:key")?, child("fdl:value")?);
            Type::Map(MapType::new(
                Arc::new(NestedField::map_key_element(key_id, key)),
                Arc::new(NestedField::map_value_element(value_id, value, false)),
            ))
        }
        "struct" => {
            let fields = node["fdl:fields"].as_array().context("no fdl:fields")?;
            let fields = fields.iter().map(|f| {
                let name = f["name"].as_str().context("struct field without name")?;
                let field = NestedField::optional(field_id(f)?, name, field_type(f)?);
                Ok(Arc::new(field))
            });
            Type::Struct(StructType::new(fields.collect::<Result<_>>()?))
        }
        _ => Type::Primitive(primitive(kind)?),
    })
}

fn field_id(node: &Value) -> Result<i32> {
    let id = node["fdl:id"].as_i64().context("no fdl:id")?;
    Ok(i32::try_from(id)?)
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
        // iceberg-rust 0.11 lacks Geometry. Restore the logical type in
        // both serialized schemas before the catalog leaves staging.
        "binary" | "geometry" => PrimitiveType::Binary,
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
    #[test]
    fn bounds_keep_only_exact_values() {
        let schema = Schema::builder()
            .with_fields(
                [
                    (1, PrimitiveType::Boolean),
                    (2, PrimitiveType::Int),
                    (3, PrimitiveType::Long),
                    (4, PrimitiveType::Float),
                    (5, PrimitiveType::Double),
                    (6, PrimitiveType::String),
                    (7, PrimitiveType::Date),
                ]
                .map(|(id, kind)| {
                    Arc::new(NestedField::optional(
                        id,
                        format!("c{id}"),
                        Type::Primitive(kind),
                    ))
                }),
            )
            .build()
            .unwrap();
        let read = |values: Value, upper| {
            let mut out: Vec<_> = bounds(&schema, Some(&values), upper).into_iter().collect();
            out.sort_by_key(|(id, _)| *id);
            out
        };
        assert_eq!(
            read(
                serde_json::json!({"1": "1", "2": "-7", "3": "4294967295", "4": "1.5",
                    "5": "0.10000000149011612", "6": "渋谷", "7": "2024-01-01", "99": "1"}),
                false
            ),
            [
                (1, Datum::bool(true)),
                (2, Datum::int(-7)),
                (3, Datum::long(4294967295i64)),
                (4, Datum::float(1.5f32)),
                (5, Datum::double(0.10000000149011612)),
                (6, Datum::string("渋谷")),
            ]
        );
        // Out of range, not finite, or not a value of the type: no bound.
        assert!(
            read(
                serde_json::json!({"1": "yes", "2": "2147483648", "3": "1.5", "4": "nan",
                    "5": "inf", "6": 3}),
                true
            )
            .is_empty()
        );
        for (upper, zero) in [(false, -0.0f64), (true, 0.0)] {
            let got = read(serde_json::json!({"4": "0.0", "5": "-0.0"}), upper);
            // Compare the serialized bounds: -0.0 equals 0.0 as a number.
            let bytes: Vec<_> = got
                .iter()
                .map(|(_, d)| d.to_bytes().unwrap().to_vec())
                .collect();
            assert_eq!(
                bytes,
                [
                    (zero as f32).to_le_bytes().to_vec(),
                    zero.to_le_bytes().to_vec()
                ]
            );
        }
    }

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

#[cfg(test)]
mod host_tests {
    use super::*;
    #[test]
    fn rejects_legacy_dir() {
        let tmp = tempfile::tempdir().unwrap();
        let project = Project {
            root: tmp.path().to_owned(),
        };
        let data =
            serde_json::json!({"fdl:publish":{"local":{"url":"https://example.org","dir":"site"}}});
        project.write_source(data.as_object().unwrap()).unwrap();
        let error = host(&project, None).err().unwrap().to_string();
        assert!(error.contains("dir") && error.contains("store"));
    }
}
