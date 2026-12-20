//! Read the current state of a DuckLake catalog as resources of a commit.
//!
//! The catalog is read as a plain DuckDB database through the tables that the
//! DuckLake specification defines, so no DuckLake extension is involved.
//! Data files are referenced where DuckLake wrote them; nothing is copied.

use anyhow::{Context, Result, bail};
use duckdb::Connection;
use serde_json::{Map, Value, json};
use std::path::Path;

/// `fdl:ducklake` in the source datapackage.json.
struct Config {
    /// The catalog file, relative to the dataset root.
    catalog: String,
    /// Where DuckLake's data path is on a host, relative to the host root.
    path: String,
}

fn config(value: &Value) -> Result<Config> {
    let catalog = value
        .get("catalog")
        .and_then(Value::as_str)
        .context("\"fdl:ducklake\" needs a \"catalog\"")?
        .to_string();
    let mut path = value
        .get("path")
        .and_then(Value::as_str)
        .unwrap_or("tables/")
        .to_string();
    if !path.ends_with('/') {
        path.push('/');
    }
    if path.starts_with('/') || path.contains("://") || path.split('/').any(|s| s == "..") {
        bail!("\"fdl:ducklake\".path must be relative to the host root");
    }
    Ok(Config { catalog, path })
}

/// Replace the resources of `manifest` with the tables of the DuckLake catalog.
/// Properties that the source gives for a table of the same name are kept.
pub fn merge(root: &Path, value: &Value, manifest: &mut Map<String, Value>) -> Result<()> {
    let config = config(value)?;
    let catalog = root.join(&config.catalog);
    if !catalog.is_file() {
        bail!("DuckLake catalog {} not found", catalog.display());
    }
    let db = Connection::open_in_memory()?;
    db.execute_batch(&format!(
        "ATTACH {} AS m (READ_ONLY)",
        sql_string(&catalog.display().to_string())
    ))?;
    let snapshot: i64 = db.query_row(
        "SELECT max(snapshot_id) FROM m.ducklake_snapshot",
        [],
        |r| r.get(0),
    )?;
    let data_path: String = db
        .query_row(
            "SELECT value FROM m.ducklake_metadata WHERE key = 'data_path' AND scope IS NULL",
            [],
            |r| r.get(0),
        )
        .context("the catalog has no data_path")?;
    let live = |t: &str| {
        format!(
            "{t}.begin_snapshot <= {snapshot} AND ({t}.end_snapshot IS NULL OR {t}.end_snapshot > {snapshot})"
        )
    };

    let source: Vec<Map<String, Value>> = manifest
        .get("resources")
        .and_then(Value::as_array)
        .map(|a| a.iter().filter_map(|r| r.as_object().cloned()).collect())
        .unwrap_or_default();

    let mut tables = db.prepare(&format!(
        "SELECT t.table_id, s.schema_name, t.table_name, s.path, s.path_is_relative,
                t.path, t.path_is_relative
         FROM m.ducklake_table t JOIN m.ducklake_schema s USING (schema_id)
         WHERE {} AND {} ORDER BY s.schema_name, t.table_name",
        live("t"),
        live("s")
    ))?;
    let tables: Vec<(i64, String, String, String, bool, String, bool)> = tables
        .query_map([], |r| {
            Ok((
                r.get(0)?,
                r.get(1)?,
                r.get(2)?,
                r.get(3)?,
                r.get(4)?,
                r.get(5)?,
                r.get(6)?,
            ))
        })?
        .collect::<Result<_, _>>()?;

    let mut resources = Vec::new();
    for (table_id, schema_name, table_name, schema_path, schema_rel, table_path, table_rel) in
        tables
    {
        let name = format!("{schema_name}.{table_name}");
        let inlined: i64 = db.query_row(
            "SELECT count(*) FROM m.ducklake_inlined_data_tables WHERE table_id = ?",
            [table_id],
            |r| r.get(0),
        )?;
        if inlined > 0 {
            bail!("table {name} has inlined data, which is not supported yet");
        }
        // Each level of DuckLake paths is either absolute or relative to the level above.
        let schema_dir = if schema_rel {
            format!("{data_path}{schema_path}")
        } else {
            schema_path
        };
        let table_dir = if table_rel {
            format!("{schema_dir}{table_path}")
        } else {
            table_path
        };
        let host_path = |path: String, relative: bool| -> Result<String> {
            let full = if relative {
                format!("{table_dir}{path}")
            } else {
                path
            };
            let rest = full
                .strip_prefix(&data_path)
                .with_context(|| format!("{full} is outside the DuckLake data path {data_path}"))?;
            Ok(format!("{}{rest}", config.path))
        };

        let mut columns = db.prepare(&format!(
            "SELECT column_id, column_name, column_type, parent_column
             FROM m.ducklake_column k WHERE table_id = ? AND {} ORDER BY column_order",
            live("k")
        ))?;
        let mut fields = Vec::new();
        let mut last_id = 0i64;
        for row in columns.query_map([table_id], |r| {
            Ok((
                r.get::<_, i64>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
                r.get::<_, Option<i64>>(3)?,
            ))
        })? {
            let (id, column, kind, parent) = row?;
            if parent.is_some() {
                bail!("table {name} has nested columns, which are not supported yet");
            }
            let (package_type, iceberg_type) =
                types(&kind).with_context(|| format!("column {column:?} of table {name}"))?;
            last_id = last_id.max(id);
            fields.push(json!({
                "name": column,
                "type": package_type,
                "fdl:id": id,
                "fdl:type": iceberg_type,
            }));
        }

        let mut deletes = db.prepare(&format!(
            "SELECT data_file_id, path, path_is_relative, delete_count, file_size_bytes
             FROM m.ducklake_delete_file x WHERE table_id = ? AND {}",
            live("x")
        ))?;
        let mut delete_files = std::collections::HashMap::new();
        for row in deletes.query_map([table_id], |r| {
            Ok((
                r.get::<_, i64>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, bool>(2)?,
                r.get::<_, i64>(3)?,
                r.get::<_, i64>(4)?,
            ))
        })? {
            let (file_id, path, relative, rows, bytes) = row?;
            delete_files.insert(
                file_id,
                json!({ "path": host_path(path, relative)?, "bytes": bytes, "rows": rows }),
            );
        }

        let mut data = db.prepare(&format!(
            "SELECT data_file_id, path, path_is_relative, record_count, file_size_bytes
             FROM m.ducklake_data_file d WHERE table_id = ? AND {}
             ORDER BY file_order NULLS LAST, data_file_id",
            live("d")
        ))?;
        let mut paths = Vec::new();
        let mut files = Vec::new();
        for row in data.query_map([table_id], |r| {
            Ok((
                r.get::<_, i64>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, bool>(2)?,
                r.get::<_, i64>(3)?,
                r.get::<_, i64>(4)?,
            ))
        })? {
            let (file_id, path, relative, rows, bytes) = row?;
            let path = host_path(path, relative)?;
            let mut entry = json!({ "path": path, "bytes": bytes, "rows": rows });
            if let Some(d) = delete_files.remove(&file_id) {
                entry["deletes"] = d;
            }
            paths.push(json!(path));
            files.push(entry);
        }
        if !delete_files.is_empty() {
            bail!("table {name} has delete files without a live data file");
        }

        let mut resource = source
            .iter()
            .find(|r| r.get("name").and_then(Value::as_str) == Some(name.as_str()))
            .cloned()
            .unwrap_or_default();
        resource.insert("name".into(), json!(name));
        resource.insert("type".into(), json!("table"));
        resource.insert("format".into(), json!("parquet"));
        resource.insert("path".into(), Value::Array(paths));
        resource.insert("schema".into(), json!({ "fields": fields }));
        resource.insert("fdl:lastColumnId".into(), json!(last_id));
        resource.insert("fdl:files".into(), Value::Array(files));
        resources.push(Value::Object(resource));
    }
    // Tables added with `fdl add` stay next to the DuckLake tables.
    for r in source {
        let name = r.get("name").and_then(Value::as_str).unwrap_or_default();
        if !resources.iter().any(|x| x["name"] == name) {
            resources.push(Value::Object(r));
        }
    }
    manifest.insert("resources".into(), Value::Array(resources));
    Ok(())
}

/// The Data Package type and the Iceberg type of a DuckLake column type.
fn types(kind: &str) -> Result<(&'static str, String)> {
    Ok(match kind {
        "boolean" => ("boolean", "boolean".into()),
        "int8" | "int16" | "int32" | "uint8" | "uint16" => ("integer", "int".into()),
        "int64" | "uint32" => ("integer", "long".into()),
        "float32" => ("number", "float".into()),
        "float64" => ("number", "double".into()),
        "varchar" => ("string", "string".into()),
        "date" => ("date", "date".into()),
        "time" => ("time", "time".into()),
        "timestamp" | "timestamp_us" => ("datetime", "timestamp".into()),
        "timestamptz" => ("datetime", "timestamptz".into()),
        "uuid" => ("string", "uuid".into()),
        _ if kind.starts_with("decimal(") => ("number", kind.to_string()),
        _ => bail!("DuckLake type {kind:?} is not supported yet"),
    })
}

/// Deleted row positions in a DuckLake delete file, sorted.
pub fn positions(file: &Path) -> Result<Vec<u64>> {
    let db = Connection::open_in_memory()?;
    let mut query = db.prepare(&format!(
        "SELECT DISTINCT pos FROM read_parquet({}) ORDER BY pos",
        sql_string(&file.display().to_string())
    ))?;
    let positions = query
        .query_map([], |r| r.get::<_, i64>(0))?
        .map(|p| Ok(u64::try_from(p?)?))
        .collect::<Result<Vec<_>>>()?;
    Ok(positions)
}

fn sql_string(s: &str) -> String {
    format!("'{}'", s.replace('\'', "''"))
}
