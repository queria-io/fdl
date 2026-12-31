//! Read the current state of a DuckLake catalog as resources of a commit.
//!
//! The catalog is read as a plain DuckDB database through the tables that the
//! DuckLake specification defines, so no DuckLake extension is involved.
//! Data files are referenced where DuckLake wrote them; nothing is copied.

use crate::disk::inside;
use crate::project::Project;
use crate::sql::{sql_ident, sql_path};
use anyhow::{Context, Result, bail};
use duckdb::Connection;
use serde_json::{Map, Value, json};
use std::path::{Path, PathBuf};

/// `fdl:ducklake` in the source datapackage.json.
pub struct Config {
    /// The catalog file, relative to the dataset root.
    pub catalog: String,
    /// Where DuckLake's data path is on a host, relative to the host root.
    pub path: String,
}

pub fn config(value: &Value) -> Result<Config> {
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
    if !inside(&path) {
        bail!("\"fdl:ducklake\".path must be relative to the host root");
    }
    Ok(Config { catalog, path })
}

pub struct Catalog {
    pub path: PathBuf,
    /// Where the data files are, whatever data path the catalog gives.
    pub data: PathBuf,
}

/// The DuckLake catalog that the source names, if any.
pub fn catalog(project: &Project) -> Result<Option<Catalog>> {
    let source = project.source()?;
    let Some(value) = source.get("fdl:ducklake") else {
        return Ok(None);
    };
    let config = config(value)?;
    let path = project.root.join(config.catalog);
    Ok(Some(Catalog {
        path,
        data: project.root.join(config.path),
    }))
}

/// Replace the resources of `manifest` with the tables of the DuckLake catalog.
/// Properties that the source gives for a table of the same name are kept.
pub fn merge(
    root: &Path,
    value: &Value,
    manifest: &mut Map<String, Value>,
    scans: &mut crate::manifest::Tables,
) -> Result<()> {
    let config = config(value)?;
    let catalog = root.join(&config.catalog);
    if !catalog.is_file() {
        bail!("DuckLake catalog {} not found", catalog.display());
    }
    let db = Connection::open_in_memory()?;
    db.execute_batch(&format!("ATTACH {} AS m (READ_ONLY)", sql_path(&catalog)))?;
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
         WHERE {} AND {} AND s.schema_name <> '_tabledoc' ORDER BY s.schema_name, t.table_name",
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

    // DuckDB would read the view in place of the table.
    let shadowed: Option<String> = db.query_row(
        &format!(
            "SELECT min(schema_name || '.' || view_name)
             FROM m.ducklake_view v JOIN m.ducklake_table t USING (schema_id)
                 JOIN m.ducklake_schema s USING (schema_id)
             WHERE lower(view_name) = lower(table_name) AND {} AND {} AND {}",
            live("v"),
            live("t"),
            live("s")
        ),
        [],
        |r| r.get(0),
    )?;
    if let Some(name) = shadowed {
        bail!("the catalog has a table and a view with the name {name}");
    }

    let mut resources = Vec::new();
    for (table_id, schema_name, table_name, schema_path, schema_rel, table_path, table_rel) in
        tables
    {
        let name = format!("{schema_name}.{table_name}");
        if inlined(&db, table_id)? {
            bail!(
                "table {name} has rows or deletions inlined in the catalog: flush them with ducklake_flush_inlined_data and write with DATA_INLINING_ROW_LIMIT 0"
            );
        }
        if let Some(column) = filled(&db, table_id, &live)? {
            bail!(
                "column {column:?} of table {name} was added with a default value, which readers do not see in files without the column: create the table again with the column"
            );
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
        let rows: Vec<(i64, String, String, Option<i64>)> = columns
            .query_map([table_id], |r| {
                Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?))
            })?
            .collect::<Result<_, _>>()?;
        let last_id = rows.iter().map(|r| r.0).max().unwrap_or(0);
        let mut fields = Vec::new();
        for (id, column, kind, parent) in &rows {
            if parent.is_some() {
                continue;
            }
            let context = || format!("column {column:?} of table {name}");
            let mut field = if NESTED.contains(&kind.as_str()) {
                let package_type = if kind == "list" { "array" } else { "object" };
                let mut field = nested(&rows, *id, kind).with_context(context)?;
                field["type"] = json!(package_type);
                field
            } else {
                let (package_type, iceberg_type) = types(kind).with_context(context)?;
                json!({ "type": package_type, "fdl:type": iceberg_type })
            };
            let field = field.as_object_mut().unwrap();
            field.insert("name".into(), json!(column));
            field.insert("fdl:id".into(), json!(id));
            fields.push(Value::Object(field.clone()));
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

        // Readers skip files by these statistics, so only exact ones are kept.
        // Bounds are normalized into FDL 2.0 canonical strings, and omitted for
        // floats with NaN or out-of-range values. Null counts are kept for top-level columns.
        let mut bounded: std::collections::HashMap<i64, &str> = rows
            .iter()
            .filter(|r| r.3.is_none())
            .filter(|r| BOUNDED.contains(&r.2.as_str()) || r.2.starts_with("decimal("))
            .map(|r| (r.0, r.2.as_str()))
            .collect();
        let counted: std::collections::HashSet<i64> = rows
            .iter()
            .filter(|r| r.3.is_none() && !NESTED.contains(&r.2.as_str()))
            .map(|r| r.0)
            .collect();
        let mut wide = std::collections::HashSet::new();
        let mut misjudged = db.prepare(&format!(
            "SELECT DISTINCT column_id FROM ({MISJUDGED}) WHERE table_id = ?"
        ))?;
        for column in misjudged.query_map([table_id], |r| r.get(0))? {
            let column = column?;
            if bounded
                .remove(&column)
                .is_some_and(|kind| kind.starts_with("decimal("))
            {
                wide.insert(column);
            }
        }
        // The files themselves have the right ones. A file that is not here,
        // or is another one than the catalog says, gets none.
        let wide: Vec<Value> = fields
            .iter()
            .filter(|f| f["fdl:id"].as_i64().is_some_and(|id| wide.contains(&id)))
            .cloned()
            .collect();
        let mut stats = db.prepare(
            "SELECT s.data_file_id, s.column_id, s.min_value, s.max_value,
                    s.contains_nan IS NOT TRUE,
                    s.value_count + s.null_count = d.record_count, s.null_count
             FROM m.ducklake_file_column_stats s
             JOIN m.ducklake_data_file d USING (data_file_id)
             WHERE s.table_id = ?
             ORDER BY s.data_file_id, s.column_id",
        )?;
        let mut statistics: std::collections::HashMap<i64, [Map<String, Value>; 3]> =
            std::collections::HashMap::new();
        for row in stats.query_map([table_id], |r| {
            Ok((
                r.get::<_, i64>(0)?,
                r.get::<_, i64>(1)?,
                r.get::<_, Option<String>>(2)?,
                r.get::<_, Option<String>>(3)?,
                r.get::<_, bool>(4)?,
                r.get::<_, Option<bool>>(5)?,
                r.get::<_, Option<i64>>(6)?,
            ))
        })? {
            let (file_id, column_id, min, max, no_nan, complete, nulls) = row?;
            let [lower, upper, null_counts] = statistics.entry(file_id).or_default();
            let key = column_id.to_string();
            if let Some(&col_type) = bounded.get(&column_id)
                && no_nan
            {
                let bound = |raw: Option<String>, is_upper| {
                    crate::bounds::normalize(col_type, raw.as_deref()?, is_upper)
                };
                // Both or neither: one is missing if the file has an infinity.
                if let (Some(min), Some(max)) = (bound(min, false), bound(max, true)) {
                    lower.insert(key.clone(), json!(min));
                    upper.insert(key.clone(), json!(max));
                }
            }
            if let (true, Some(true), Some(nulls)) = (counted.contains(&column_id), complete, nulls)
            {
                null_counts.insert(key, json!(nulls));
            }
        }

        let mut data = db.prepare(&format!(
            "SELECT data_file_id, path, path_is_relative, record_count, file_size_bytes
             FROM m.ducklake_data_file d WHERE table_id = ? AND {}
             ORDER BY file_order NULLS LAST, data_file_id",
            live("d")
        ))?;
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
            let mut found = statistics.remove(&file_id).unwrap_or_default();
            let file = root.join(&path);
            if !wide.is_empty()
                && file
                    .metadata()
                    .is_ok_and(|m| i64::try_from(m.len()) == Ok(bytes))
                && let Ok(stats) = crate::bounds::ducklake_stats(&file, &wide)
                && i64::try_from(stats.rows) == Ok(rows)
            {
                found[0].extend(stats.lower);
                found[1].extend(stats.upper);
            }
            for (key, values) in ["lower", "upper", "nulls"].into_iter().zip(found) {
                if !values.is_empty() {
                    entry[key] = Value::Object(values);
                }
            }
            if let Some(d) = delete_files.remove(&file_id) {
                entry["deletes"] = d;
            }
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
        resource.remove("path");
        resource.insert("schema".into(), json!({ "fields": fields }));
        resource.insert("fdl:lastColumnId".into(), json!(last_id));
        scans.insert(name.clone(), serde_json::from_value(Value::Array(files))?);
        resources.push(Value::Object(resource));
    }
    // Tables added with `fdl table add` stay next to the DuckLake tables.
    for r in source {
        let name = r.get("name").and_then(Value::as_str).unwrap_or_default();
        if !resources.iter().any(|x| x["name"] == name) {
            resources.push(Value::Object(r));
        }
    }
    manifest.insert("resources".into(), Value::Array(resources));
    Ok(())
}

/// DuckLake column types, besides decimals, whose file statistics become normalized
/// FDL/Iceberg bounds.
const BOUNDED: [&str; 19] = [
    "boolean",
    "int8",
    "int16",
    "int32",
    "uint8",
    "uint16",
    "int64",
    "uint32",
    "float32",
    "float64",
    "varchar",
    "date",
    "time",
    "timestamp",
    "timestamp_us",
    "timestamp_ms",
    "timestamp_s",
    "timestamp_ns",
    "timestamptz",
];

/// The columns of the catalog `m` whose file statistics may be wrong, so that
/// readers skip files that hold what they look for: those that ever were decimals
/// of more than 18 digits. DuckDB 1.5.0 to 1.5.4 wrote wrong ones, nothing in the
/// catalog tells which version wrote a file, and they stay when the type changes.
/// The statistics in the Parquet files are right.
pub const MISJUDGED: &str = r"SELECT table_id, column_id FROM m.ducklake_column
     WHERE TRY_CAST(regexp_extract(column_type, '^decimal\((\d+),', 1) AS INTEGER) > 18";

/// A column that was added to the table with a default value. DuckLake gives the
/// value to the rows of files without the column, where other readers find null.
/// The catalog cannot tell which files those are: compaction makes them newer
/// than the column, and DuckLake may keep statistics of the value for them.
fn filled(db: &Connection, table: i64, live: &dyn Fn(&str) -> String) -> Result<Option<String>> {
    let mut query = db.prepare(&format!(
        "SELECT c.column_name FROM m.ducklake_column c
         WHERE c.table_id = ?1 AND {} AND c.initial_default IS NOT NULL
           AND (SELECT min(begin_snapshot) FROM m.ducklake_column
                WHERE table_id = ?1 AND column_id = c.column_id)
             > (SELECT min(begin_snapshot) FROM m.ducklake_table WHERE table_id = ?1)
           AND EXISTS (FROM m.ducklake_data_file d WHERE d.table_id = ?1 AND {})
         ORDER BY c.column_order LIMIT 1",
        live("c"),
        live("d")
    ))?;
    Ok(query.query_map([table], |r| r.get(0))?.next().transpose()?)
}

/// Whether the catalog itself holds rows of a table, or deletions from its
/// files. Neither is in the files, so readers would miss them. DuckLake also
/// registers empty tables for rows, which are harmless.
fn inlined(db: &Connection, table_id: i64) -> Result<bool> {
    let mut query = db.prepare(
        "SELECT table_name FROM duckdb_tables() WHERE database_name = 'm' AND (table_name = ?
             OR table_name IN (SELECT table_name FROM m.ducklake_inlined_data_tables WHERE table_id = ?))",
    )?;
    let deletions = format!("ducklake_inlined_delete_{table_id}");
    let tables: Vec<String> = query
        .query_map(duckdb::params![deletions, table_id], |r| r.get(0))?
        .collect::<Result<_, _>>()?;
    for table in tables {
        let live = if table == deletions {
            "true".to_owned()
        } else {
            // Named `end_snapshot` before DuckLake 1.1. The columns of the
            // table itself come after it.
            let end: String = db.query_row(
                "SELECT column_name FROM duckdb_columns()
                 WHERE database_name = 'm' AND table_name = ?
                     AND column_name IN ('end_snapshot', '_ducklake_end_snapshot')
                 ORDER BY column_index LIMIT 1",
                [&table],
                |r| r.get(0),
            )?;
            format!("{} IS NULL", sql_ident(&end))
        };
        let sql = format!("SELECT count(*) FROM m.{} WHERE {live}", sql_ident(&table));
        if db.query_row(&sql, [], |r| r.get::<_, i64>(0))? > 0 {
            return Ok(true);
        }
    }
    Ok(false)
}

const NESTED: [&str; 3] = ["list", "struct", "map"];

/// The type of a column or of a column inside it: `fdl:type`, and `fdl:element`
/// for a list, `fdl:fields` for a struct, `fdl:key` and `fdl:value` for a map.
fn nested(rows: &[(i64, String, String, Option<i64>)], id: i64, kind: &str) -> Result<Value> {
    if !NESTED.contains(&kind) {
        // Only top-level geometry columns carry CRS information in FDL.
        let iceberg_type = if kind == "geometry" {
            "binary".to_owned()
        } else {
            types(kind)?.1
        };
        return Ok(json!({ "fdl:type": iceberg_type }));
    }
    let mut children = Vec::new();
    for (child, name, kind, _) in rows.iter().filter(|r| r.3 == Some(id)) {
        let mut node = nested(rows, *child, kind).with_context(|| format!("in {name:?}"))?;
        node["fdl:id"] = json!(child);
        children.push((name, node));
    }
    let mut out = json!({ "fdl:type": kind });
    match (kind, &mut children[..]) {
        ("list", [(_, element)]) => out["fdl:element"] = element.take(),
        ("map", [(_, key), (_, value)]) => {
            out["fdl:key"] = key.take();
            out["fdl:value"] = value.take();
        }
        ("struct", [_, ..]) => {
            out["fdl:fields"] = children
                .into_iter()
                .map(|(name, mut node)| {
                    node["name"] = json!(name);
                    node
                })
                .collect();
        }
        _ => bail!("unexpected columns inside a {kind}"),
    }
    Ok(out)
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
        // Iceberg has no JSON type: the text is kept as a string.
        "json" => ("any", "string".into()),
        "geometry" => ("any", "geometry".into()),
        "blob" => ("any", "binary".into()),
        _ if kind.starts_with("decimal(") => ("number", kind.to_string()),
        "int128" | "uint64" | "uint128" => {
            bail!("Iceberg has no type for {kind}: cast it to BIGINT or DECIMAL")
        }
        _ => bail!("DuckLake type {kind:?} is not supported"),
    })
}

/// Deleted row positions in a DuckLake delete file, sorted.
pub fn positions(file: &Path) -> Result<Vec<u64>> {
    let db = Connection::open_in_memory()?;
    crate::profile::load(&db, "parquet")?;
    let mut query = db.prepare(&format!(
        "SELECT DISTINCT pos FROM read_parquet({}) ORDER BY pos",
        sql_path(file)
    ))?;
    let positions = query
        .query_map([], |r| r.get::<_, i64>(0))?
        .map(|p| Ok(u64::try_from(p?)?))
        .collect::<Result<Vec<_>>>()?;
    Ok(positions)
}
