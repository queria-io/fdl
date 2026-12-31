//! The DuckLake catalog that each commit keeps, so that the next build can
//! write on where the last one ended.

use crate::disk::{sha256_file, write_json};
use crate::ducklake;
use crate::host::Host;
use crate::manifest::{
    DATA_PATH, HEAD, KEPT, WITHDRAWN, dataset_id, legacy_manifest_name, manifest_name,
};
use crate::project::{Project, SOURCE, STATE_DIR};
use crate::sql::{sql_ident, sql_path, sql_string};
use crate::versions::{Listed, retry_conflicts, version_list};
use anyhow::{Context, Result, bail, ensure};
use duckdb::Connection;
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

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
pub fn keep(project: &Project, host: Option<&Host>) -> Result<Option<Value>> {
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
    let from = project.root.join(&config.catalog);
    // With the full URL, readers can attach the copy as it is. Elsewhere, as in
    // a mirror, the path has to be given.
    let url = host.map(|host| host.url.clone());
    let url = url.or_else(|| crate::host::default_url(&source));
    // A `file://` URL would tell where the dataset is on this machine.
    let url = url.filter(|url| !url.starts_with("file://"));
    let url = url.map(|url| format!("{url}{}", config.path));
    let data = url.as_deref().unwrap_or(&config.path);
    let reason = copy_latest(&from, &to, data).context("cannot copy the DuckLake catalog")?;
    if let Some(reason) = reason {
        eprintln!(
            "warning: the DuckLake catalog is not kept, so `fdl ducklake fetch` cannot get it: {reason}"
        );
        return Ok(None);
    }
    let mut entry = json!({
        "bytes": fs::metadata(&to)?.len(),
        "hash": format!("sha256:{}", sha256_file(&to)?),
    });
    // So a reader can tell without opening the copy.
    if let Some(url) = url {
        entry[DATA_PATH] = json!(url);
    }
    Ok(Some(entry))
}

/// Name a new copy after its commit. A copy of an earlier commit has a path.
pub fn settle(project: &Project, manifest: &mut Map<String, Value>, id: &str) -> Result<()> {
    if let Some(entry) = manifest.get_mut(KEPT)
        && entry.get("path").is_none()
    {
        let path = name(id);
        fs::rename(draft(project), local(project, &path))?;
        entry["path"] = json!(path);
        let mut lineage = Lineage::read(project)?;
        if let Some(base) = &lineage.pushed {
            entry[BASE] = json!(base);
        }
        lineage.last = Some(path);
        lineage.write(project)?;
    }
    Ok(())
}

/// Copy a catalog without its history. Earlier snapshots hold values of rows
/// that later versions no longer have, and name files that may be deleted.
/// They go into a new file, since DuckDB leaves deleted rows in the old one.
/// Returns why the catalog must not be public, if so.
fn copy_latest(from: &Path, to: &Path, data_path: &str) -> Result<Option<String>> {
    let db = Connection::open_in_memory()?;
    db.execute_batch(&format!("ATTACH {} AS m (READ_ONLY)", sql_path(from)))?;
    let encrypted: bool = db.query_row(
        "SELECT count(*) > 0 FROM m.ducklake_metadata WHERE key = 'encrypted' AND value = 'true'",
        [],
        |r| r.get(0),
    )?;
    if encrypted {
        return Ok(Some("it holds the keys of encrypted files".into()));
    }
    // DuckDB 1.5 can open the copy even if 2.0 wrote to the catalog. The many
    // small tables would take several megabytes with the default block size.
    let storage: Option<String> = db.query_row(
        "SELECT regexp_extract(tags['storage_version'], '^v[0-9.]+') FROM duckdb_databases()
         WHERE database_name = 'm'",
        [],
        |r| r.get(0),
    )?;
    let Some(storage) = storage.filter(|v| !v.is_empty()) else {
        return Ok(Some("it is not in a DuckDB database".into()));
    };
    let storage = if storage.starts_with("v1.") {
        storage.as_str()
    } else {
        "v1.5.0"
    };
    db.execute_batch(&format!(
        "ATTACH {} AS c (STORAGE_VERSION {}, BLOCK_SIZE 16384); COPY FROM DATABASE m TO c (SCHEMA)",
        sql_path(to),
        sql_string(storage)
    ))?;
    let mut query = db.prepare(
        "SELECT table_name, list(column_name ORDER BY column_index)
             FILTER (column_name IN ('table_id', 'data_file_id', 'file_id', 'macro_id', 'mapping_id', 'end_snapshot', '_ducklake_end_snapshot'))::VARCHAR[]::JSON::VARCHAR
         FROM duckdb_columns() WHERE database_name = 'm' GROUP BY table_name ORDER BY table_name",
    )?;
    let tables: Vec<(String, Option<String>)> = query
        .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?
        .collect::<Result<_, _>>()?;
    // The legacy schema is not distributed, so the next build has no files of it.
    const LEGACY: &str = "SELECT schema_id FROM m.ducklake_schema WHERE schema_name = '_tabledoc'";
    let tables_kept = format!(
        "SELECT table_id FROM m.ducklake_table
         WHERE end_snapshot IS NULL AND schema_id NOT IN ({LEGACY})"
    );
    let files = format!(
        "SELECT data_file_id FROM m.ducklake_data_file
         WHERE end_snapshot IS NULL AND table_id IN ({tables_kept})"
    );
    const LATEST: &str = "SELECT max(snapshot_id) FROM m.ducklake_snapshot";
    let has_macros = tables.iter().any(|(name, _)| name == "ducklake_macro_impl");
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
                         WHERE table_id IN ({tables_kept}))",
                    sql_string(t)
                )
            }
            "ducklake_schema" | "ducklake_view" => {
                format!("{live} AND schema_id NOT IN ({LEGACY})")
            }
            "ducklake_name_mapping" => format!(
                "mapping_id IN (SELECT mapping_id FROM m.ducklake_column_mapping
                     WHERE table_id IN ({tables_kept}))"
            ),
            _ if has("macro_id") => format!(
                "{live} AND macro_id IN (SELECT macro_id FROM m.ducklake_macro WHERE end_snapshot IS NULL)"
            ),
            _ if has("data_file_id") => format!("{live} AND data_file_id IN ({files})"),
            _ if has("table_id") => {
                format!("{live} AND (table_id IS NULL OR table_id IN ({tables_kept}))")
            }
            _ => live,
        };
        let table = sql_ident(&table);
        db.execute_batch(&format!(
            "INSERT INTO c.{table} SELECT * FROM m.{table} WHERE {keep}"
        ))?;
    }
    // DuckLake does not narrow these when rows are deleted, so they may be
    // values that are gone. Without them it reads the statistics of the files.
    db.execute_batch(
        "UPDATE c.ducklake_table_column_stats
         SET min_value = NULL, max_value = NULL, extra_stats = NULL",
    )?;
    // Without these, readers use the statistics in the files.
    db.execute_batch(&format!(
        "UPDATE c.ducklake_file_column_stats SET min_value = NULL, max_value = NULL
         WHERE (table_id, column_id) IN ({})",
        ducklake::MISJUDGED
    ))?;
    // Where the build wrote is of no use to others. Files that were added by
    // their full path become relative to their table, as the others are.
    let data: String = db.query_row(
        "SELECT value FROM c.ducklake_metadata WHERE key = 'data_path' AND scope IS NULL",
        [],
        |r| r.get(0),
    )?;
    for files in ["ducklake_data_file", "ducklake_delete_file"] {
        db.execute(
            &format!(
                "UPDATE c.{files} f SET path = substr(f.path, length(d.dir) + 1), path_is_relative = true
                 FROM (SELECT t.table_id, ? || s.path || t.path AS dir
                       FROM c.ducklake_table t JOIN c.ducklake_schema s USING (schema_id)
                       WHERE t.path_is_relative AND s.path_is_relative) d
                 WHERE f.table_id = d.table_id AND NOT f.path_is_relative AND starts_with(f.path, d.dir)"
            ),
            [&data],
        )?;
    }
    let outside: i64 = db.query_row(
        "SELECT (SELECT count(*) FROM c.ducklake_data_file WHERE NOT path_is_relative)
              + (SELECT count(*) FROM c.ducklake_delete_file WHERE NOT path_is_relative)
              + (SELECT count(*) FROM c.ducklake_table WHERE NOT path_is_relative)
              + (SELECT count(*) FROM c.ducklake_schema WHERE NOT path_is_relative)",
        [],
        |r| r.get(0),
    )?;
    if outside > 0 {
        return Ok(Some(format!("{outside} of its paths are absolute")));
    }
    // DuckLake 0.3, of DuckDB 1.4, has no macros.
    let macros = if has_macros {
        "UNION ALL SELECT macro_name, sql FROM c.ducklake_macro JOIN c.ducklake_macro_impl USING (macro_id)"
    } else {
        ""
    };
    // A string that starts with an absolute path, as in `read_csv('/home/me/a.csv')`.
    // DuckDB stores `FROM '/home/me/a.csv'` with double quotes.
    let named: Option<String> = db.query_row(
        &format!(
            r#"SELECT min(name) FROM (SELECT view_name AS name, sql FROM c.ducklake_view {macros})
              WHERE regexp_matches(sql, '[''"](file:)?(//)?(/[^/''"]+/|~/|[A-Za-z]:[\\/])')"#
        ),
        [],
        |r| r.get(0),
    )?;
    if let Some(name) = named {
        return Ok(Some(format!(
            "the SQL of {name} names a directory of this machine"
        )));
    }
    db.execute(
        "UPDATE c.ducklake_metadata SET value = ? WHERE key = 'data_path' AND scope IS NULL",
        [data_path],
    )?;
    db.execute_batch("DETACH c")?;
    Ok(None)
}
/// In the entry of a catalog, the pushed one that it was built on.
const BASE: &str = "base";

/// Which catalogs of commits the one of the source goes on from.
#[derive(Default, Serialize, Deserialize)]
struct Lineage {
    /// The one that was fetched or committed last.
    last: Option<String>,
    /// The latest of them that is on a host.
    pushed: Option<String>,
}

impl Lineage {
    fn file(project: &Project) -> PathBuf {
        project.root.join(STATE_DIR).join("lineage.json")
    }

    fn read(project: &Project) -> Result<Self> {
        let file = Self::file(project);
        if !file.exists() {
            return Ok(Self::default());
        }
        Ok(serde_json::from_slice(&fs::read(file)?)?)
    }

    fn write(&self, project: &Project) -> Result<()> {
        write_json(&Self::file(project), &json!(self))
    }
}

/// The path of the catalog of a manifest.
fn catalog(manifest: &Map<String, Value>) -> Option<&str> {
    manifest.get(KEPT)?["path"].as_str()
}

/// Note that the catalog of a commit is on the host. Commits that keep the
/// catalog of an earlier one, such as those of `--meta-only`, change nothing.
pub async fn pushed(
    project: &Project,
    host: &Host,
    id: &str,
    manifest: &Map<String, Value>,
) -> Result<()> {
    let path = name(id);
    if catalog(manifest) != Some(&path) {
        return Ok(());
    }
    let store = &host.store;
    retry_conflicts(async || {
        let current = store.read(HEAD).await?;
        let written = match current {
            // UUIDv7 sorts by time.
            Some(head) if std::str::from_utf8(&head.bytes)?.trim() >= id => true,
            Some(head) => {
                let etag = head.etag.as_deref();
                store.replace(HEAD, format!("{id}\n").into(), etag).await?
            }
            None => store.create(HEAD, format!("{id}\n").into()).await?,
        };
        Ok(written.then_some(()))
    })
    .await?;
    let mut lineage = Lineage::read(project)?;
    if lineage.last.as_ref() == Some(&path) && lineage.pushed.as_ref() != Some(&path) {
        lineage.pushed = Some(path);
        lineage.write(project)?;
    }
    Ok(())
}

/// The manifest of a commit on the host, unless it is missing or legacy-withdrawn.
pub async fn pushed_manifest(host: &Host, id: &str) -> Result<Option<Map<String, Value>>> {
    uuid::Uuid::parse_str(id).context("invalid commit ID")?;
    let object = match host.store.read(&manifest_name(id)).await? {
        Some(o) => Some(o),
        None => host.store.read(&legacy_manifest_name(id)).await?,
    };
    let Some(object) = object else {
        return Ok(None);
    };
    let manifest = crate::manifest::parse_manifest(&object.bytes)?;
    if manifest.contains_key(WITHDRAWN) {
        return Ok(None);
    }
    ensure!(
        manifest.get("fdl:commit") == Some(&json!(id)),
        "the manifest of commit {id} is of another commit"
    );
    Ok(Some(manifest))
}

/// The commit whose catalog was pushed last, if it goes on from the catalog of
/// the latest version. The parents of a commit do not tell: `fdl commit --to`
/// puts it after the latest version, whatever it was built on.
async fn unpublished(
    host: &Host,
    versions: &[Listed],
    latest: Option<&Map<String, Value>>,
) -> Result<Option<(String, Map<String, Value>)>> {
    let Some(head) = host.store.read(HEAD).await? else {
        return Ok(None);
    };
    let head = std::str::from_utf8(&head.bytes)?.trim().to_owned();
    let skip = |why: &str| {
        eprintln!("warning: commit {head} was pushed last, but {why}");
        Ok(None)
    };
    let Some(manifest) = pushed_manifest(host, &head).await? else {
        return skip("it is withdrawn or missing");
    };
    let Some(latest) = latest else {
        return Ok(Some((head, manifest)));
    };
    let latest = catalog(latest);
    if catalog(&manifest) == latest {
        return Ok(None);
    }
    let mut id = head.clone();
    let mut next = manifest.clone();
    loop {
        // `fdl restore` went back behind it.
        if let Some(version) = versions.iter().find(|v| v.commit == id) {
            return skip(&format!(
                "it holds the data of version {}, which is not the latest",
                version.number
            ));
        }
        let base = next.get(KEPT).and_then(|kept| kept[BASE].as_str());
        if base.is_some() && base == latest {
            return Ok(Some((head, manifest)));
        }
        let older = { base.and_then(|base| base.strip_prefix("commits/")?.strip_suffix(".db")) }
            .filter(|older| *older < id.as_str());
        let Some(older) = older.map(str::to_owned) else {
            return skip("it was not built on the latest version");
        };
        let Some(older_manifest) = pushed_manifest(host, &older).await? else {
            return skip("a commit that it was built on is withdrawn or missing");
        };
        (id, next) = (older, older_manifest);
    }
}

/// `fdl ducklake fetch`: put the catalog of a version where `fdl:ducklake` names it.
/// Returns the version, or None if there is nothing to build on.
pub async fn fetch(
    project: &Project,
    host: &Host,
    version: &str,
    pushed: bool,
) -> Result<Option<String>> {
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
    let versions = match host.store.read(SOURCE).await? {
        Some(_) => version_list(host).await?,
        None => Vec::new(),
    };
    let commit = if pushed {
        let latest = match versions.is_empty() {
            true => None,
            false => Some(Listed::latest(&versions)?.manifest(host).await?),
        };
        unpublished(host, &versions, latest.as_deref()).await?
    } else {
        None
    };
    let (name, manifest) = match &commit {
        Some((id, manifest)) => (format!("commit {id}"), manifest.clone()),
        None if versions.is_empty() => return Ok(None),
        None => {
            let version = Listed::find(&versions, version)?;
            version.has_data()?;
            let manifest = version.manifest(host).await?;
            (version.number.to_string(), manifest.descriptor)
        }
    };
    // The source may still have the name of the property from before 2.0.0.
    let id = source.get("id").or_else(|| source.get("fdl:id"));
    if dataset_id(&manifest) != id.and_then(Value::as_str) {
        bail!("{name} has another dataset id");
    }
    let entry =
        { manifest.get(KEPT) }.with_context(|| format!("{name} has no DuckLake catalog"))?;
    let path = entry["path"].as_str().context("catalog without path")?;
    let object = host.store.read(path).await?;
    let object = object.with_context(|| format!("missing {path}"))?;
    let hash = format!("sha256:{}", hex::encode(Sha256::digest(&object.bytes)));
    if entry["hash"] != json!(hash) {
        bail!("{path} differs from what was pushed (SHA-256 mismatch)");
    }
    if let Some((id, _)) = &commit {
        // The next commit follows this one, and need not read its data again.
        adopt(project, host, id).await?;
    }
    if let Some(dir) = to.parent() {
        fs::create_dir_all(dir)?;
    }
    fs::File::create_new(&to)?.write_all(&object.bytes)?;
    // The build writes here, not at the URL.
    Connection::open(&to)?.execute(
        "UPDATE ducklake_metadata SET value = ? WHERE key = 'data_path' AND scope IS NULL",
        [&config.path],
    )?;
    let path = Some(path.to_owned());
    let lineage = Lineage {
        last: path.clone(),
        pushed: path,
    };
    lineage.write(project)?;
    Ok(Some(name))
}

/// Make a commit of the host the last one here, unless there is a later one.
async fn adopt(project: &Project, host: &Host, id: &str) -> Result<()> {
    let dir = project.commit_dir(id);
    if !dir.exists() {
        let object = match host.store.read(&manifest_name(id)).await? {
            Some(o) => Some(o),
            None => host.store.read(&legacy_manifest_name(id)).await?,
        };
        let object = object.with_context(|| format!("missing commit {id}"))?;
        let manifest = crate::manifest::parse_manifest(&object.bytes)?;
        ensure!(
            manifest.get("fdl:commit") == Some(&json!(id)),
            "commit mismatch"
        );
        crate::local::freeze(
            project,
            id,
            crate::local::remote(host, manifest).await?,
            Some(host),
            Some(&object.bytes),
        )
        .await?;
    }
    if project.head()?.is_none_or(|head| head.as_str() < id) {
        crate::local::advance(project, id)?;
    }
    Ok(())
}
