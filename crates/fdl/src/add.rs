//! `fdl add`: import a single file as a table with DuckDB.

use crate::package::{self, FileInfo, Project};
use anyhow::{Context, Result, bail};
use duckdb::Connection;
use serde_json::{Map, Value, json};
use std::fs;
use std::path::Path;

/// One column: its Data Package type, its Iceberg type and the cast that
/// makes DuckDB write a Parquet type Iceberg readers accept.
struct Column {
    name: String,
    package_type: &'static str,
    iceberg_type: String,
    cast: Option<&'static str>,
}

/// `encoding` is that of a text file that is not UTF-8.
pub fn add(
    project: &Project,
    file: &Path,
    name: Option<&str>,
    encoding: Option<&str>,
) -> Result<String> {
    if !file.is_file() {
        bail!("{} is not a file", file.display());
    }
    if fs::metadata(file)?.len() == 0 {
        bail!("{} is empty", file.display());
    }
    let name = match name {
        Some(n) => n.to_string(),
        None => file
            .file_stem()
            .and_then(|s| s.to_str())
            .context("cannot derive a table name from the file name")?
            .to_lowercase()
            .replace(['.', ' '], "_"),
    };
    package::check_name(&name)?;

    let db = Connection::open_in_memory()?;
    let decoded = encoding.map(|label| decode(file, label)).transpose()?;
    let input = match &decoded {
        Some(decoded) => decoded.path().to_owned(),
        None => file.canonicalize()?,
    };
    let input = sql_string(&input.display().to_string());
    let columns = describe(&db, &input).map_err(explain)?;

    let mut source = project.source()?;
    let resources = source
        .get_mut("resources")
        .and_then(Value::as_array_mut)
        .context("datapackage.json has no resources array")?;
    let existing = resources
        .iter()
        .position(|r| r.get("name").and_then(Value::as_str) == Some(name.as_str()));
    // Keep column IDs stable across re-imports so readers can follow renames later.
    let previous_ids = existing
        .map(|i| field_ids(&resources[i]))
        .unwrap_or_default();
    // Never reuse the ID of a dropped column: remember the highest ID issued.
    let last_issued = existing
        .and_then(|i| resources[i].get("fdl:lastColumnId").and_then(Value::as_i64))
        .unwrap_or(0);
    let mut next_id = previous_ids
        .iter()
        .map(|(_, id)| *id)
        .max()
        .unwrap_or(0)
        .max(last_issued)
        + 1;
    let mut fields = Vec::new();
    let mut ids = Vec::new();
    for c in &columns {
        let id = match previous_ids.iter().find(|(n, _)| n == &c.name) {
            Some((_, id)) => *id,
            None => {
                next_id += 1;
                next_id - 1
            }
        };
        ids.push((c.name.clone(), id));
        fields.push(json!({
            "name": c.name,
            "type": c.package_type,
            "fdl:id": id,
            "fdl:type": c.iceberg_type,
        }));
    }

    let dir = project.root.join("tables").join(&name);
    fs::create_dir_all(&dir)?;
    let unfinished = tempfile::tempdir_in(&dir)?;
    let output = unfinished.path().join("data.parquet");
    let select = columns
        .iter()
        .map(|c| {
            let q = sql_ident(&c.name);
            match c.cast {
                Some(t) => format!("CAST({q} AS {t}) AS {q}"),
                None => q,
            }
        })
        .collect::<Vec<_>>()
        .join(", ");
    let field_ids = ids
        .iter()
        .map(|(n, id)| format!("{}: {id}", sql_string(n)))
        .collect::<Vec<_>>()
        .join(", ");
    // Preserve the Parquet GEOMETRY logical type and its CRS for push.
    let geo = if columns.iter().any(|c| c.iceberg_type == "geometry") {
        ", GEOPARQUET_VERSION 'BOTH'"
    } else {
        ""
    };
    db.execute_batch(&format!(
        "COPY (SELECT {select} FROM {input}) TO {} (FORMAT parquet, FIELD_IDS {{{field_ids}}}{geo})",
        sql_string(&output.display().to_string())
    ))
    .map_err(|e| explain(e.into()))?;
    // Named after its content, so importing the same rows again changes nothing.
    let relative = format!("tables/{name}/{}.parquet", package::sha256_file(&output)?);
    fs::rename(&output, project.root.join(&relative))?;

    let mut resource = match existing {
        Some(i) => resources[i].as_object().cloned().unwrap_or_default(),
        None => Map::new(),
    };
    resource.insert("name".into(), json!(name));
    resource.insert("path".into(), json!([relative]));
    resource.insert("format".into(), json!("parquet"));
    resource.insert("mediatype".into(), json!("application/vnd.apache.parquet"));
    resource.insert("schema".into(), json!({ "fields": fields }));
    resource.insert("fdl:lastColumnId".into(), json!(next_id - 1));
    match existing {
        Some(i) => resources[i] = Value::Object(resource),
        None => resources.push(Value::Object(resource)),
    }
    project.write_source(&source)?;
    Ok(name)
}

/// `fdl remove`: take a table out of the source. Its files stay, since commits
/// that are not pushed yet may need them.
pub fn remove(project: &Project, table: &str) -> Result<String> {
    let name = crate::descriptions::qualified(table);
    let mut source = project.source()?;
    let resources = source.get_mut("resources").and_then(Value::as_array_mut);
    let resources = resources.context("datapackage.json has no resources array")?;
    let position = resources.iter().position(|r| {
        { r["name"].as_str() }.is_some_and(|r| crate::descriptions::qualified(r) == name)
    });
    let position = position.with_context(|| {
        format!(
            "no table {table} in datapackage.json. Tables of a DuckLake catalog are dropped there"
        )
    })?;
    resources.remove(position);
    project.write_source(&source)?;
    Ok(name)
}

/// A copy of a text file in UTF-8. DuckDB takes the format from the extension.
fn decode(file: &Path, label: &str) -> Result<tempfile::NamedTempFile> {
    let encoding = encoding_rs::Encoding::for_label(label.as_bytes())
        .with_context(|| format!("unknown encoding {label:?}: use a name such as shift_jis"))?;
    let bytes = fs::read(file)?;
    let (text, _, broken) = encoding.decode(&bytes);
    if broken {
        bail!("{} is not {}", file.display(), encoding.name());
    }
    let extension = file.extension().and_then(|e| e.to_str()).unwrap_or("csv");
    let copy = tempfile::Builder::new()
        .suffix(&format!(".{extension}"))
        .tempfile()?;
    fs::write(copy.path(), text.as_bytes())?;
    Ok(copy)
}

/// DuckDB appends the settings of its CSV reader and suggests options that
/// `fdl add` does not have. Keep what is wrong.
fn explain(error: anyhow::Error) -> anyhow::Error {
    let text = format!("{error:#}");
    if text.contains("not utf-8 encoded") {
        return anyhow::anyhow!(
            "the file is not UTF-8: name its encoding, for example with `--encoding shift_jis`"
        );
    }
    let problem = text.split("\n\n").next().unwrap_or(&text);
    let problem = problem.trim_end_matches("Error code 1: Unknown error code");
    anyhow::anyhow!("{}", problem.trim_end_matches([' ', ':', '\n']))
}

/// Size, hash and row count of a local Parquet file.
pub fn file_info(path: &Path) -> Result<FileInfo> {
    let bytes = fs::metadata(path)
        .with_context(|| format!("data file {} is missing", path.display()))?
        .len();
    let db = Connection::open_in_memory()?;
    let rows: i64 = db.query_row(
        &format!(
            "SELECT sum(num_rows) FROM parquet_file_metadata({})",
            sql_string(&path.display().to_string())
        ),
        [],
        |r| r.get(0),
    )?;
    Ok(FileInfo {
        bytes,
        sha256: package::sha256_file(path)?,
        rows: rows as u64,
    })
}

fn describe(db: &Connection, input: &str) -> Result<Vec<Column>> {
    let mut stmt = db.prepare(&format!("DESCRIBE SELECT * FROM {input}"))?;
    let rows = stmt.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))?;
    let mut columns = Vec::new();
    for row in rows {
        let (name, duck) = row?;
        let (package_type, iceberg_type, cast) = map_type(&duck).with_context(|| {
            format!("column {name:?} has type {duck}, which FDL cannot distribute yet")
        })?;
        columns.push(Column {
            name,
            package_type,
            iceberg_type,
            cast,
        });
    }
    if columns.is_empty() {
        bail!("the file has no columns");
    }
    Ok(columns)
}

fn map_type(duck: &str) -> Option<(&'static str, String, Option<&'static str>)> {
    let t = duck.to_uppercase();
    let simple = |p: &'static str, i: &str, c: Option<&'static str>| Some((p, i.to_string(), c));
    match t.as_str() {
        "BOOLEAN" => simple("boolean", "boolean", None),
        "TINYINT" | "SMALLINT" | "UTINYINT" | "USMALLINT" => {
            simple("integer", "int", Some("INTEGER"))
        }
        "INTEGER" => simple("integer", "int", None),
        "UINTEGER" => simple("integer", "long", Some("BIGINT")),
        "BIGINT" => simple("integer", "long", None),
        "FLOAT" => simple("number", "float", None),
        "DOUBLE" => simple("number", "double", None),
        "VARCHAR" => simple("string", "string", None),
        "DATE" => simple("date", "date", None),
        "TIME" => simple("time", "time", None),
        "TIMESTAMP" => simple("datetime", "timestamp", None),
        "TIMESTAMP_S" | "TIMESTAMP_MS" => simple("datetime", "timestamp", Some("TIMESTAMP")),
        "TIMESTAMP WITH TIME ZONE" => simple("datetime", "timestamptz", None),
        "GEOMETRY" => simple("any", "geometry", None),
        _ if t.starts_with("GEOMETRY(") => simple("any", "geometry", None),
        "BLOB" => simple("any", "binary", None),
        "UUID" => simple("string", "uuid", None),
        _ if t.starts_with("DECIMAL(") => {
            let inner = t.trim_start_matches("DECIMAL(").trim_end_matches(')');
            let (p, s) = inner.split_once(',')?;
            let (p, s): (u32, u32) = (p.trim().parse().ok()?, s.trim().parse().ok()?);
            (p <= 38).then(|| ("number", format!("decimal({p},{s})"), None))
        }
        _ => None,
    }
}

fn field_ids(resource: &Value) -> Vec<(String, i64)> {
    resource
        .pointer("/schema/fields")
        .and_then(Value::as_array)
        .map(|fields| {
            fields
                .iter()
                .filter_map(|f| {
                    Some((
                        f.get("name")?.as_str()?.to_string(),
                        f.get("fdl:id")?.as_i64()?,
                    ))
                })
                .collect()
        })
        .unwrap_or_default()
}

pub fn sql_string(s: &str) -> String {
    format!("'{}'", s.replace('\'', "''"))
}

pub fn sql_ident(s: &str) -> String {
    format!("\"{}\"", s.replace('"', "\"\""))
}

#[cfg(test)]
mod tests {
    use super::map_type;

    #[test]
    fn maps_decimal_and_rejects_hugeint() {
        assert_eq!(map_type("DECIMAL(10,2)").unwrap().1, "decimal(10,2)");
        assert!(map_type("HUGEINT").is_none());
        assert!(map_type("STRUCT(a INTEGER)").is_none());
    }
}
