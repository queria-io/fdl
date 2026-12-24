//! The DuckLake catalog that each commit keeps, so that the next build can
//! write on where the last one ended.

use crate::add::sql_ident;
use crate::ducklake::{self, sql_string};
use crate::package::{Project, STATE_DIR, sha256_file};
use crate::publish::{Listed, version_list};
use crate::push::Host;
use anyhow::{Context, Result, bail};
use duckdb::Connection;
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

/// The file in a commit manifest.
pub const KEPT: &str = "fdl:ducklakeCatalog";

/// Where the file of a commit is, on a host and under `.fdl/`.
fn name(id: &str) -> String {
    format!("commits/{id}.db")
}

pub fn local(project: &Project, path: &str) -> PathBuf {
    project.root.join(STATE_DIR).join(path)
}

fn draft(project: &Project) -> PathBuf {
    project.root.join(STATE_DIR).join("ducklake.db")
}

/// Copy the latest snapshot of the source's catalog. The entry has no path
/// until `settle` gives it the commit ID.
pub fn keep(project: &Project) -> Result<Option<Value>> {
    let source = project.source()?;
    let Some(value) = source.get("fdl:ducklake") else {
        return Ok(None);
    };
    let config = ducklake::config(value)?;
    let to = draft(project);
    fs::create_dir_all(to.parent().unwrap())?;
    if to.exists() {
        fs::remove_file(&to)?;
    }
    copy_latest(&project.root.join(&config.catalog), &to, &config.path)
        .context("cannot copy the DuckLake catalog")?;
    Ok(Some(json!({
        "bytes": fs::metadata(&to)?.len(),
        "hash": format!("sha256:{}", sha256_file(&to)?),
    })))
}

/// Name a new copy after its commit. A copy of an earlier commit has a path.
pub fn settle(project: &Project, manifest: &mut Map<String, Value>, id: &str) -> Result<()> {
    if let Some(entry) = manifest.get_mut(KEPT)
        && entry.get("path").is_none()
    {
        let path = name(id);
        fs::rename(draft(project), local(project, &path))?;
        entry["path"] = json!(path);
    }
    Ok(())
}

/// Copy a catalog without its history. Earlier snapshots hold values of rows
/// that later versions no longer have, and name files that may be deleted.
/// They go into a new file, since DuckDB leaves deleted rows in the old one.
fn copy_latest(from: &Path, to: &Path, data_path: &str) -> Result<()> {
    let db = Connection::open_in_memory()?;
    let quoted = |path: &Path| sql_string(&path.display().to_string());
    db.execute_batch(&format!("ATTACH {} AS m (READ_ONLY)", quoted(from)))?;
    // The version of DuckDB that builds the dataset has to open the copy. Its
    // many small tables would take several megabytes with the default block size.
    let storage: Option<String> = db.query_row(
        "SELECT regexp_extract(tags['storage_version'], '^v[0-9.]+') FROM duckdb_databases()
         WHERE database_name = 'm'",
        [],
        |r| r.get(0),
    )?;
    let storage = storage.filter(|v| !v.is_empty());
    let storage = storage.context("unknown DuckDB storage version")?;
    db.execute_batch(&format!(
        "ATTACH {} AS c (STORAGE_VERSION {}, BLOCK_SIZE 16384); COPY FROM DATABASE m TO c (SCHEMA)",
        quoted(to),
        sql_string(&storage)
    ))?;
    let mut query = db.prepare(
        "SELECT table_name, list(column_name ORDER BY column_index)
             FILTER (column_name IN ('table_id', 'data_file_id', 'file_id', 'end_snapshot', '_ducklake_end_snapshot'))::VARCHAR[]::JSON::VARCHAR
         FROM duckdb_columns() WHERE database_name = 'm' GROUP BY table_name ORDER BY table_name",
    )?;
    let tables: Vec<(String, Option<String>)> = query
        .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?
        .collect::<Result<_, _>>()?;
    const TABLES: &str = "SELECT table_id FROM m.ducklake_table WHERE end_snapshot IS NULL";
    let files = format!(
        "SELECT data_file_id FROM m.ducklake_data_file
         WHERE end_snapshot IS NULL AND table_id IN ({TABLES})"
    );
    const LATEST: &str = "SELECT max(snapshot_id) FROM m.ducklake_snapshot";
    for (table, columns) in tables {
        let columns: Vec<String> = serde_json::from_str(columns.as_deref().unwrap_or("[]"))?;
        let has = |name: &str| columns.iter().any(|c| c == name);
        // In a table of inlined rows, the columns of DuckLake come first.
        let end = { columns.iter() }.find(|c| c.ends_with("end_snapshot"));
        let live = end.map_or("true".into(), |end| format!("{} IS NULL", sql_ident(end)));
        let keep = match table.as_str() {
            "ducklake_snapshot" | "ducklake_snapshot_changes" => {
                format!("snapshot_id = ({LATEST})")
            }
            // These are files of earlier versions.
            "ducklake_files_scheduled_for_deletion" => "false".into(),
            t if t.starts_with("ducklake_inlined_delete_") => format!("file_id IN ({files})"),
            t if t.starts_with("ducklake_inlined_data_") && t != "ducklake_inlined_data_tables" => {
                format!(
                    "{live} AND {} IN (SELECT table_name FROM m.ducklake_inlined_data_tables
                         WHERE table_id IN ({TABLES}))",
                    sql_string(t)
                )
            }
            _ if has("data_file_id") => format!("{live} AND data_file_id IN ({files})"),
            _ if has("table_id") => {
                format!("{live} AND (table_id IS NULL OR table_id IN ({TABLES}))")
            }
            _ => live,
        };
        let table = sql_ident(&table);
        db.execute_batch(&format!(
            "INSERT INTO c.{table} SELECT * FROM m.{table} WHERE {keep}"
        ))?;
    }
    // Where the build wrote is of no use to others. Paths under it are
    // relative, unless files were added by their full path.
    let absolute: i64 = db.query_row(
        "SELECT (SELECT count(*) FROM c.ducklake_data_file WHERE NOT path_is_relative)
              + (SELECT count(*) FROM c.ducklake_delete_file WHERE NOT path_is_relative)
              + (SELECT count(*) FROM c.ducklake_table WHERE NOT path_is_relative)
              + (SELECT count(*) FROM c.ducklake_schema WHERE NOT path_is_relative)",
        [],
        |r| r.get(0),
    )?;
    if absolute == 0 {
        db.execute(
            "UPDATE c.ducklake_metadata SET value = ? WHERE key = 'data_path' AND scope IS NULL",
            [data_path],
        )?;
    }
    db.execute_batch("DETACH c")?;
    Ok(())
}

/// `fdl fetch`: put the catalog of a version where `fdl:ducklake` names it.
/// Returns the version, or None if nothing is published.
pub async fn fetch(project: &Project, host: &Host, version: &str) -> Result<Option<String>> {
    let source = project.source()?;
    let config = source.get("fdl:ducklake");
    let config = ducklake::config(config.context("datapackage.json has no \"fdl:ducklake\"")?)?;
    let to = project.root.join(&config.catalog);
    let wal = project.root.join(format!("{}.wal", config.catalog));
    for path in [&to, &wal] {
        if path.exists() {
            bail!("{} already exists: move it away first", path.display());
        }
    }
    if host.store.read(crate::package::SOURCE).await?.is_none() {
        return Ok(None);
    }
    let versions = version_list(host).await?;
    let version = Listed::find(&versions, version)?;
    version.has_data()?;
    let manifest = version.manifest(host).await?;
    if manifest.get("fdl:id") != source.get("fdl:id") {
        bail!("version {} has another \"fdl:id\"", version.number);
    }
    let number = version.number.to_string();
    let entry = { manifest.get(KEPT) }
        .with_context(|| format!("version {number} has no DuckLake catalog"))?;
    let path = entry["path"].as_str().context("catalog without path")?;
    let object = host.store.read(path).await?;
    let object = object.with_context(|| format!("missing {path}"))?;
    let hash = format!("sha256:{}", hex::encode(Sha256::digest(&object.bytes)));
    if entry["hash"] != json!(hash) {
        bail!("{path} differs from what was published (SHA-256 mismatch)");
    }
    if let Some(dir) = to.parent() {
        fs::create_dir_all(dir)?;
    }
    fs::File::create_new(&to)?.write_all(&object.bytes)?;
    Ok(Some(number))
}
