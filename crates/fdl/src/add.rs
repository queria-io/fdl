//! `fdl table add`: import a single file as a table with DuckDB.

use crate::commit::FileInfo;
use crate::disk;
use crate::manifest::qualified;
use crate::project::{self, Project};
use crate::sql::{sql_ident, sql_path, sql_string};
use anyhow::{Context, Result, bail};
use duckdb::Connection;
use serde_json::{Map, Value, json};
use std::fs;
use std::path::Path;

/// Recursive schema representation for a column imported by `fdl table add`.
#[derive(Clone, Debug, PartialEq)]
enum TypeNode {
    Primitive {
        package_type: &'static str,
        iceberg_type: String,
        cast: Option<&'static str>,
    },
    List(Box<TypeNode>),
    Map(Box<TypeNode>, Box<TypeNode>),
    Struct(Vec<(String, TypeNode)>),
}

impl TypeNode {
    fn package_type(&self) -> &'static str {
        match self {
            Self::Primitive { package_type, .. } => package_type,
            Self::List(_) => "array",
            Self::Map(_, _) | Self::Struct(_) => "object",
        }
    }

    fn has_geometry(&self) -> bool {
        matches!(self, Self::Primitive { iceberg_type, .. } if iceberg_type == "geometry")
    }

    fn cast(&self) -> Option<&'static str> {
        match self {
            Self::Primitive { cast, .. } => *cast,
            _ => None,
        }
    }

    /// Build the manifest field object and DuckDB `FIELD_IDS` value for this node.
    fn assign_ids(&self, id: i64, next_id: &mut i64, nested: bool) -> (Value, String) {
        match self {
            Self::Primitive {
                package_type,
                iceberg_type,
                ..
            } => {
                // Only top-level geometry columns carry CRS information in FDL.
                let iceberg = if nested && iceberg_type == "geometry" {
                    "binary"
                } else {
                    iceberg_type.as_str()
                };
                let mut node = json!({ "fdl:id": id, "fdl:type": iceberg });
                if !nested {
                    node["type"] = json!(package_type);
                }
                (node, id.to_string())
            }
            Self::List(elem) => {
                let elem_id = alloc(next_id);
                let (elem_node, elem_fid) = elem.assign_ids(elem_id, next_id, true);
                let mut node = json!({
                    "fdl:id": id,
                    "fdl:type": "list",
                    "fdl:element": elem_node,
                });
                if !nested {
                    node["type"] = json!("array");
                }
                let fid = format!("{{__duckdb_field_id: {id}, element: {elem_fid}}}");
                (node, fid)
            }
            Self::Map(k, v) => {
                let k_id = alloc(next_id);
                let v_id = alloc(next_id);
                let (k_node, k_fid) = k.assign_ids(k_id, next_id, true);
                let (v_node, v_fid) = v.assign_ids(v_id, next_id, true);
                let mut node = json!({
                    "fdl:id": id,
                    "fdl:type": "map",
                    "fdl:key": k_node,
                    "fdl:value": v_node,
                });
                if !nested {
                    node["type"] = json!("object");
                }
                let fid = format!("{{__duckdb_field_id: {id}, key: {k_fid}, value: {v_fid}}}");
                (node, fid)
            }
            Self::Struct(children) => {
                let mut child_nodes = Vec::with_capacity(children.len());
                let mut fid_parts = vec![format!("__duckdb_field_id: {id}")];
                for (name, child) in children {
                    let cid = alloc(next_id);
                    let (mut cnode, cfid) = child.assign_ids(cid, next_id, true);
                    cnode["name"] = json!(name);
                    child_nodes.push(cnode);
                    fid_parts.push(format!("{}: {cfid}", sql_string(name)));
                }
                let mut node = json!({
                    "fdl:id": id,
                    "fdl:type": "struct",
                    "fdl:fields": child_nodes,
                });
                if !nested {
                    node["type"] = json!("object");
                }
                let fid = format!("{{{}}}", fid_parts.join(", "));
                (node, fid)
            }
        }
    }
}

fn alloc(next_id: &mut i64) -> i64 {
    let id = *next_id;
    *next_id += 1;
    id
}

struct Column {
    name: String,
    node: TypeNode,
}

/// A type for a column, given as COLUMN=TYPE.
pub type Typed = (String, String);

pub fn typed(value: &str) -> Result<Typed> {
    let (column, name) = value.rsplit_once('=').context("expected COLUMN=TYPE")?;
    let allowed = |c: char| c.is_ascii_alphanumeric() || "_(), []\"'".contains(c);
    if column.is_empty() || name.is_empty() || !name.chars().all(allowed) {
        bail!("expected COLUMN=TYPE");
    }
    Ok((column.to_owned(), duckdb_type(name).to_owned()))
}

/// The types of Data Package, or else those of DuckDB.
fn duckdb_type(name: &str) -> &str {
    match name.to_lowercase().as_str() {
        "string" => "VARCHAR",
        "integer" => "BIGINT",
        "number" => "DOUBLE",
        "datetime" => "TIMESTAMP",
        _ => name,
    }
}

/// Always `<schema>.<table>`, defaulting unqualified CLI input to `main.<table>`.
fn table_name(name: &str) -> Result<String> {
    let parts: Vec<_> = name.split('.').collect();
    if parts.len() > 2 || !parts.iter().all(|part| project::identifier(part)) {
        bail!(
            "invalid table name {name:?}: give one with --name, as <table> or <schema>.<table>, with lowercase letters, digits and '_', not starting with a digit"
        );
    }
    Ok(qualified(name))
}

/// `encoding` is that of a text file that is not UTF-8. Columns without a type
/// in `types` take the one that DuckDB finds. Returns lines to print.
pub fn add(
    project: &Project,
    file: &Path,
    name: Option<&str>,
    encoding: Option<&str>,
    types: &[Typed],
) -> Result<Vec<String>> {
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
            .replace(['.', ' ', '-'], "_"),
    };
    let name = table_name(&name)?;

    let db = Connection::open_in_memory()?;
    for extension in ["json", "parquet"] {
        crate::profile::load(&db, extension)?;
    }
    let decoded = encoding.map(|label| decode(file, label)).transpose()?;
    let input = match &decoded {
        Some(decoded) => decoded.path().to_owned(),
        None => file.canonicalize()?,
    };
    let mut source = project.source()?;
    let resources = source
        .get_mut("resources")
        .and_then(Value::as_array_mut)
        .context("datapackage.json has no resources array")?;
    let existing = resources.iter().position(|r| {
        r.get("name")
            .and_then(Value::as_str)
            .is_some_and(|n| qualified(n) == name)
    });
    let strings = existing.map(|i| string_columns(&resources[i]));
    let input = input_sql(&db, &input, types, &strings.unwrap_or_default()).map_err(explain)?;
    let columns = describe(&db, &input).map_err(explain)?;
    if let Some((name, _)) = { types.iter() }.find(|(n, _)| !columns.iter().any(|c| c.name == *n)) {
        bail!("no column {name:?} in {}", file.display());
    }
    // Keep column IDs stable across re-imports so readers can follow renames later.
    let previous_ids = existing
        .map(|i| field_ids(&resources[i]))
        .unwrap_or_default();
    // Never reuse the ID of a dropped column: remember the highest ID issued.
    let last_issued = existing
        .and_then(|i| resources[i].get("fdl:lastColumnId").and_then(Value::as_i64))
        .unwrap_or(0);
    let mut next_id = existing
        .map(|i| max_field_id(&resources[i]))
        .unwrap_or(0)
        .max(last_issued)
        + 1;
    let mut fields = Vec::new();
    let mut fid_entries = Vec::new();
    for c in &columns {
        let id = match previous_ids.iter().find(|(n, _)| n == &c.name) {
            Some((_, id)) => *id,
            None => alloc(&mut next_id),
        };
        let (mut field, fid) = c.node.assign_ids(id, &mut next_id, false);
        field["name"] = json!(c.name);
        fields.push(field);
        fid_entries.push(format!("{}: {fid}", sql_string(&c.name)));
    }

    let folder = format!("tables/{}", name.replace('.', "/"));
    let dir = project.root.join(&folder);
    fs::create_dir_all(&dir)?;
    let unfinished = tempfile::tempdir_in(&dir)?;
    let output = unfinished.path().join("data.parquet");
    let select = columns
        .iter()
        .map(|c| {
            let q = sql_ident(&c.name);
            match c.node.cast() {
                Some(t) => format!("CAST({q} AS {t}) AS {q}"),
                None => q,
            }
        })
        .collect::<Vec<_>>()
        .join(", ");
    let field_ids = fid_entries.join(", ");
    // Preserve the Parquet GEOMETRY logical type and its CRS for push.
    let geo = if columns.iter().any(|c| c.node.has_geometry()) {
        ", GEOPARQUET_VERSION 'BOTH'"
    } else {
        ""
    };
    db.execute_batch(&format!(
        "COPY (SELECT {select} FROM {input}) TO {} (FORMAT parquet, FIELD_IDS {{{field_ids}}}{geo})",
        sql_path(&output)
    ))
    .map_err(|e| explain(e.into()))?;
    // Named after its content, so importing the same rows again changes nothing.
    let relative = format!("{folder}/{}.parquet", disk::sha256_file(&output)?);
    fs::rename(&output, project.root.join(&relative))?;

    let mut resource = match existing {
        Some(i) => resources[i].as_object().cloned().unwrap_or_default(),
        None => Map::new(),
    };
    resource.insert("name".into(), json!(name));
    resource.insert("path".into(), json!([relative]));
    resource.insert("format".into(), json!("parquet"));
    resource.insert("mediatype".into(), json!("application/vnd.apache.parquet"));
    let mut schema = json!({ "fields": fields });
    for key in ["primaryKey", "uniqueKeys", "foreignKeys"] {
        if let Some(value) = resource.get("schema").and_then(|s| s.get(key)) {
            schema[key] = value.clone();
        }
    }
    resource.insert("schema".into(), schema);
    resource.insert("fdl:lastColumnId".into(), json!(next_id - 1));
    match existing {
        Some(i) => resources[i] = Value::Object(resource),
        None => resources.push(Value::Object(resource)),
    }
    project.write_source(&source)?;
    let title = match existing {
        Some(_) => "replaced table",
        None => "added table",
    };
    let width = columns.iter().map(|c| c.name.chars().count()).max();
    let width = width.unwrap_or(0);
    let column = |c: &Column| format!("  {:width$}  {}", c.name, c.node.package_type());
    Ok([format!("{title} {name}")]
        .into_iter()
        .chain(columns.iter().map(column))
        .collect())
}

/// Columns that were text stay text, so that importing a later file, whose
/// values may all look like numbers, does not change the type.
fn string_columns(resource: &Value) -> Vec<String> {
    let fields = resource.pointer("/schema/fields").and_then(Value::as_array);
    { fields.into_iter().flatten() }
        .filter(|field| field["type"] == "string" && field["fdl:type"] == "string")
        .filter_map(|field| Some(field["name"].as_str()?.to_owned()))
        .collect()
}

/// What to read the rows from, with the types of the columns.
fn input_sql(db: &Connection, file: &Path, types: &[Typed], strings: &[String]) -> Result<String> {
    let path = sql_path(file);
    let name = file.display().to_string().to_lowercase();
    let is_csv = [".csv", ".tsv", ".csv.gz", ".tsv.gz", ".csv.zst", ".tsv.zst"]
        .iter()
        .any(|end| name.ends_with(end));
    let found = names_and_types(db, &path)?;
    let text = |column: &str| (column.to_owned(), "VARCHAR".to_owned());
    let kept = |typed: &[Typed]| -> Vec<Typed> {
        { found.iter().map(|(column, _)| column) }
            .filter_map(|column| typed.iter().find(|(c, _)| c == column).cloned())
            .collect()
    };
    let known: Vec<Typed> = { types.iter().cloned() }
        .chain(strings.iter().map(|column| text(column)))
        .collect();
    if !is_csv {
        let casts: Vec<_> = { kept(&known).into_iter() }
            .map(|(c, t)| format!("CAST({0} AS {t}) AS {0}", sql_ident(&c)))
            .collect();
        return Ok(match casts.is_empty() {
            true => path,
            false => format!("(SELECT * REPLACE ({}) FROM {path})", casts.join(", ")),
        });
    }
    let header: bool = db.query_row(
        &format!("SELECT HasHeader FROM sniff_csv({path})"),
        [],
        |r| r.get(0),
    )?;
    // Without the types of all columns, DuckDB takes text columns for no header.
    let read = |typed: &[Typed]| {
        let typed: Vec<_> = { typed.iter() }
            .map(|(c, t)| format!("{}: {}", sql_string(c), sql_string(t)))
            .collect();
        match typed.is_empty() {
            true => path.clone(),
            false => format!(
                "read_csv({path}, header = {header}, types = {{{}}})",
                typed.join(", ")
            ),
        }
    };
    // A number that starts with 0 is a code, such as that of a municipality.
    let integers: Vec<_> = { found.iter() }
        .filter(|(column, t)| t == "BIGINT" && !known.iter().any(|(c, _)| c == column))
        .map(|(column, _)| text(column))
        .collect();
    let mut codes = Vec::new();
    if !integers.is_empty() {
        let source = read(&integers);
        for (column, _) in &integers {
            let sql = format!(
                "SELECT coalesce(bool_or(regexp_matches({}, '^0[0-9]')), false) FROM {source}",
                sql_ident(column)
            );
            if db.query_row(&sql, [], |r| r.get(0))? {
                codes.push(text(column));
            }
        }
    }
    Ok(read(&kept(&[known, codes].concat())))
}

/// `fdl table remove`: take a table out of the source. Its files stay, since commits
/// that are not pushed yet may need them.
pub fn remove(project: &Project, table: &str) -> Result<String> {
    let name = qualified(table);
    let mut source = project.source()?;
    let resources = source.get_mut("resources").and_then(Value::as_array_mut);
    let resources = resources.context("datapackage.json has no resources array")?;
    let position = resources
        .iter()
        .position(|r| r["name"].as_str().is_some_and(|r| qualified(r) == name));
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
/// `fdl table add` does not have. Keep what is wrong.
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

/// Size, hash, row count, and normalized column bounds/nulls of a local Parquet file.
pub fn file_info(path: &Path, fields: &[Value]) -> Result<FileInfo> {
    let bytes = fs::metadata(path)
        .with_context(|| format!("data file {} is missing", path.display()))?
        .len();
    let stats = crate::bounds::parquet_stats(path, fields)?;
    Ok(FileInfo {
        bytes,
        sha256: disk::sha256_file(path)?,
        rows: stats.rows,
        lower: stats.lower,
        upper: stats.upper,
        nulls: stats.nulls,
    })
}

fn names_and_types(db: &Connection, input: &str) -> Result<Vec<(String, String)>> {
    let mut stmt = db.prepare(&format!("DESCRIBE SELECT * FROM {input}"))?;
    let rows = stmt.query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?;
    Ok(rows.collect::<Result<_, _>>()?)
}

fn describe(db: &Connection, input: &str) -> Result<Vec<Column>> {
    let mut columns = Vec::new();
    for (name, duck) in names_and_types(db, input)? {
        let node = parse_type(&duck).with_context(|| {
            format!("column {name:?} has type {duck}, which FDL cannot distribute yet")
        })?;
        columns.push(Column { name, node });
    }
    if columns.is_empty() {
        bail!("the file has no columns");
    }
    Ok(columns)
}

fn parse_type(duck: &str) -> Option<TypeNode> {
    let raw = duck.trim();
    if let Some(inner) = raw.strip_suffix("[]") {
        return Some(TypeNode::List(Box::new(parse_type(inner)?)));
    }
    let upper = raw.to_uppercase();
    if upper.starts_with("MAP(") && raw.ends_with(')') {
        let inner = &raw[4..raw.len() - 1];
        let parts = split_top_level(inner, ',');
        if parts.len() != 2 {
            return None;
        }
        return Some(TypeNode::Map(
            Box::new(parse_type(parts[0])?),
            Box::new(parse_type(parts[1])?),
        ));
    }
    if upper.starts_with("STRUCT(") && raw.ends_with(')') {
        let inner = &raw[7..raw.len() - 1];
        let parts = split_top_level(inner, ',');
        if parts.is_empty() {
            return None;
        }
        let mut fields = Vec::with_capacity(parts.len());
        for part in parts {
            let (name, kind) = split_struct_field(part)?;
            fields.push((name, parse_type(kind)?));
        }
        return Some(TypeNode::Struct(fields));
    }
    let (package_type, iceberg_type, cast) = map_primitive(&upper)?;
    Some(TypeNode::Primitive {
        package_type,
        iceberg_type,
        cast,
    })
}

fn split_top_level(text: &str, delim: char) -> Vec<&str> {
    let mut parts = Vec::new();
    let mut depth = 0usize;
    let mut quote: Option<char> = None;
    let mut start = 0usize;
    let mut chars = text.char_indices().peekable();
    while let Some((i, c)) = chars.next() {
        if let Some(q) = quote {
            if c == q {
                if chars.peek().is_some_and(|&(_, next)| next == q) {
                    chars.next();
                } else {
                    quote = None;
                }
            }
            continue;
        }
        match c {
            '"' | '\'' => quote = Some(c),
            '(' | '[' => depth += 1,
            ')' | ']' => depth = depth.saturating_sub(1),
            c if c == delim && depth == 0 => {
                parts.push(text[start..i].trim());
                start = i + c.len_utf8();
            }
            _ => {}
        }
    }
    let tail = text[start..].trim();
    if !tail.is_empty() {
        parts.push(tail);
    }
    parts
}

fn split_struct_field(entry: &str) -> Option<(String, &str)> {
    let s = entry.trim();
    if let Some(rest) = s.strip_prefix('"') {
        let mut name = String::new();
        let mut chars = rest.char_indices().peekable();
        while let Some((i, c)) = chars.next() {
            if c == '"' {
                if chars.peek().is_some_and(|&(_, next)| next == '"') {
                    chars.next();
                    name.push('"');
                } else {
                    let ty = rest[i + 1..].trim();
                    return (!name.is_empty() && !ty.is_empty()).then_some((name, ty));
                }
            } else {
                name.push(c);
            }
        }
        None
    } else {
        let idx = s.find(char::is_whitespace)?;
        let name = s[..idx].to_owned();
        let ty = s[idx..].trim();
        (!name.is_empty() && !ty.is_empty()).then_some((name, ty))
    }
}

fn map_primitive(t: &str) -> Option<(&'static str, String, Option<&'static str>)> {
    let simple = |p: &'static str, i: &str, c: Option<&'static str>| Some((p, i.to_string(), c));
    match t {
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
        "JSON" => simple("any", "string", Some("VARCHAR")),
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

fn max_field_id(value: &Value) -> i64 {
    let mut best = 0;
    if let Some(id) = value.get("fdl:id").and_then(Value::as_i64) {
        best = best.max(id);
    }
    if let Some(obj) = value.as_object() {
        for v in obj.values() {
            best = best.max(max_field_id(v));
        }
    } else if let Some(arr) = value.as_array() {
        for v in arr {
            best = best.max(max_field_id(v));
        }
    }
    best
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn maps_decimal_json_and_nested_types_and_rejects_hugeint() {
        assert!(matches!(
            parse_type("DECIMAL(10,2)"),
            Some(TypeNode::Primitive { iceberg_type, .. }) if iceberg_type == "decimal(10,2)"
        ));
        assert!(matches!(
            parse_type("JSON"),
            Some(TypeNode::Primitive { package_type: "any", iceberg_type, cast: Some("VARCHAR") }) if iceberg_type == "string"
        ));
        assert!(parse_type("HUGEINT").is_none());
        assert!(matches!(
            parse_type("STRUCT(a INTEGER, \"b c\" VARCHAR[])"),
            Some(TypeNode::Struct(fields)) if fields.len() == 2 && fields[1].0 == "b c"
        ));
        assert!(matches!(
            parse_type("MAP(VARCHAR, INTEGER[])"),
            Some(TypeNode::Map(_, _))
        ));
    }

    #[test]
    fn imports_nested_and_json_columns_with_parquet_stats() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let root = dir.path().to_path_buf();
        project::init(&root, Some("nested_test"))?;
        let project = Project::open(&root)?;
        let input = root.join("items.json");
        fs::write(
            &input,
            r#"{"id": 1, "tags": ["a", "b"], "meta": {"k": 10}, "day": "2026-12-25"}
{"id": 2, "tags": ["c"], "meta": {"k": 20}, "day": "2026-12-26"}"#,
        )?;
        let lines = add(&project, &input, None, None, &[])?;
        assert!(lines[0].contains("main.items"), "{lines:?}");
        let source = project.source()?;
        let resource = &source["resources"][0];
        assert_eq!(resource["name"], "main.items");
        let path = root.join(resource["path"][0].as_str().unwrap());
        let fields = resource["schema"]["fields"].as_array().unwrap();
        let info = file_info(&path, fields)?;
        assert_eq!(info.rows, 2);
        let id_key = fields[0]["fdl:id"].to_string();
        assert_eq!(info.lower[&id_key], json!("1"));
        assert_eq!(info.upper[&id_key], json!("2"));
        assert_eq!(fields.len(), 4);
        assert!(fields.iter().all(|field| field["fdl:id"].is_number()));
        Ok(())
    }
}
