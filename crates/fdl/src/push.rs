//! `fdl push`: copy a commit to a host and write Iceberg metadata with the host's URL.

use crate::package::{self, Project, SOURCE};
use anyhow::{Context, Result, bail};
use iceberg::io::FileIO;
use iceberg::spec::{
    DataContentType, DataFileBuilder, DataFileFormat, FormatVersion, ManifestListWriter,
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
            let path = file
                .get("path")
                .and_then(Value::as_str)
                .context("file entry without path")?;
            let hash = file.get("hash").and_then(Value::as_str).unwrap_or_default();
            let target = host.dir.join(path);
            if target.exists() {
                if format!("sha256:{}", package::sha256_file(&target)?) != hash {
                    bail!(
                        "{path} already exists on host {} with different content",
                        host.name
                    );
                }
                continue;
            }
            fs::create_dir_all(target.parent().unwrap())?;
            let tmp = target.with_extension("tmp");
            fs::copy(project.root.join(path), &tmp)
                .with_context(|| format!("cannot copy {path}"))?;
            fs::rename(&tmp, &target)?;
        }
    }

    // 2. Iceberg metadata, generated for this host.
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()?;
    for resource in &resources {
        runtime.block_on(write_table(host, id, resource))?;
    }

    // 3. The manifest, last: readers enter through it.
    fs::create_dir_all(target.parent().unwrap())?;
    let tmp = target.with_extension("json.tmp");
    fs::copy(&manifest_path, &tmp)?;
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

async fn write_table(host: &Host, id: &str, resource: &Map<String, Value>) -> Result<()> {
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

    let mut list = ManifestListWriter::v3(
        io.new_output(local("metadata/snap-1.avro"))?
            .writer()
            .await?,
        snapshot_id,
        None,
        1,
        Some(0),
    );
    list.add_manifests([entry].into_iter())?;
    list.close().await?;

    let summary = HashMap::from([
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
        nested.push(Arc::new(NestedField::optional(
            id as i32,
            name,
            Type::Primitive(primitive(kind)?),
        )));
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
