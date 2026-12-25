//! Primary keys: whether the data keeps what the author declared.

use crate::add::sql_ident;
use crate::ducklake::Catalog;
use crate::package::Project;
use crate::profile::{Source, data};
use anyhow::{Result, bail};
use serde_json::{Map, Value};

const KEY: &str = "primary_key";
/// Repeated keys that an error shows.
const EXAMPLES: usize = 3;

/// Refuse a table whose primary key repeats or is empty. A table that has the
/// files, columns and key of the parent was checked before. A table that cannot
/// be read, such as one whose files are only on the host, is not checked.
pub fn check(
    project: &Project,
    resources: &[Value],
    parent: Option<&Map<String, Value>>,
    ducklake: Option<&Catalog>,
) -> Result<()> {
    let previous = parent
        .and_then(|p| p.get("resources"))
        .and_then(Value::as_array)
        .map_or(&[][..], Vec::as_slice);
    let same = |a: &Value, b: &Value| {
        a["name"] == b["name"] && a.get(KEY) == b.get(KEY) && data(a) == data(b)
    };
    let changed = resources.iter().filter(|r| {
        r.get("fdl:files").is_some()
            && !columns(r).is_empty()
            && !previous.iter().any(|p| same(p, r))
    });
    let mut source = None;
    let mut errors = Vec::new();
    for resource in changed {
        let name = resource["name"].as_str().unwrap_or_default();
        let source = source.get_or_insert_with(|| Source::open(project, ducklake));
        let found = match source {
            Ok(source) => violations(source, resource),
            Err(e) => Err(anyhow::anyhow!("{e:#}")),
        };
        match found {
            Ok(found) => errors.extend(found.into_iter().map(|e| format!("{name}: {e}"))),
            Err(e) => eprintln!("warning: primary key of table {name} not checked: {e:#}"),
        }
    }
    // A debug build of DuckDB asserts on dropping a database that loaded DuckLake.
    std::mem::forget(source);
    if !errors.is_empty() {
        bail!(
            "primary keys do not identify rows: correct the data or the declaration\n  {}",
            errors.join("\n  ")
        );
    }
    Ok(())
}

fn columns(resource: &Value) -> Vec<&str> {
    let key = resource.get(KEY).and_then(Value::as_array);
    key.into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect()
}

fn violations(source: &Source, resource: &Value) -> Result<Vec<String>> {
    let relation = source.relation(resource)?;
    let columns = columns(resource);
    let quoted: Vec<_> = columns.iter().map(|c| sql_ident(c)).collect();
    let shown = columns.join(", ");
    let mut found = Vec::new();

    let empty: Vec<_> = quoted.iter().map(|c| format!("{c} IS NULL")).collect();
    let empty = empty.join(" OR ");
    let count = format!("SELECT count(*) FROM {relation} WHERE {empty}");
    let rows: i64 = source.db.query_row(&count, [], |r| r.get(0))?;
    if rows > 0 {
        found.push(format!("({shown}) is empty in {rows} rows"));
    }

    let list = quoted.join(", ");
    let repeated = source.json(&format!(
        "SELECT to_json({{
             'keys': count(*), 'rows': sum(n),
             'examples': list(key ORDER BY n DESC, key) FILTER (i <= {EXAMPLES})
         }})::VARCHAR FROM (
             SELECT n, key, row_number() OVER (ORDER BY n DESC, key) AS i FROM (
                 SELECT count(*) AS n, concat_ws(', ', {list}) AS key
                 FROM {relation} WHERE NOT ({empty}) GROUP BY {list} HAVING n > 1))"
    ))?;
    if repeated["keys"].as_u64().unwrap_or(0) > 0 {
        let examples = repeated["examples"].as_array().into_iter().flatten();
        let examples: Vec<_> = examples
            .filter_map(Value::as_str)
            .map(|e| format!("({e})"))
            .collect();
        found.push(format!(
            "{} values of ({shown}) repeat, in {} rows, such as {}",
            repeated["keys"],
            repeated["rows"],
            examples.join(", ")
        ));
    }
    Ok(found)
}
