//! Validate the keys of one snapshot against its logical tables.

use crate::manifest::UNCHECKED;
use crate::profile::{Source, Sources, data};
use crate::sql::sql_ident;
use anyhow::{Context, Result, bail};
use serde_json::{Map, Value, json};

const PRIMARY: &str = "primary_key";
const UNIQUE: &str = "unique_keys";
const FOREIGN: &str = "foreign_keys";
const KINDS: [&str; 3] = [PRIMARY, UNIQUE, FOREIGN];
const EXAMPLES: usize = 3;

fn list(value: &Value) -> &[Value] {
    value.as_array().map_or(&[], Vec::as_slice)
}

fn unchecked(table: &Value, kind: &str) -> bool {
    list(&table[UNCHECKED]).iter().any(|v| v == kind)
}

pub(crate) fn mark(resource: &mut Value, kind: &str, missing: bool) {
    // Old readers copied through arbitrary schema extensions without checking
    // them. An explicit list (even empty) identifies the new validation path.
    let records_checks = ["uniqueKeys", "foreignKeys"]
        .iter()
        .any(|k| resource["schema"].get(k).is_some());
    if !missing && !records_checks && resource.get(UNCHECKED).is_none() {
        return;
    }
    let marks: Vec<_> = KINDS
        .into_iter()
        .filter(|&k| {
            if k == kind {
                missing
            } else {
                unchecked(resource, k)
            }
        })
        .collect();
    if marks.is_empty() && !records_checks {
        resource.as_object_mut().unwrap().shift_remove(UNCHECKED);
    } else {
        resource[UNCHECKED] = json!(marks);
    }
}

fn target<'a>(resources: &'a [Value], table: &'a Value, fk: &Value) -> Option<&'a Value> {
    match fk["reference"].get("resource") {
        Some(name) => resources
            .iter()
            .find(|r| r["name"] == *name && crate::manifest::is_table(r)),
        None => Some(table),
    }
}

// Structure checks have already established that the referenced columns
// form exactly the primary key or one of the unique keys.
fn target_kind(table: &Value, fk: &Value) -> &'static str {
    let pk = crate::manifest::primary_key(table).map(list).unwrap_or(&[]);
    let fields = list(&fk["reference"]["fields"]);
    if pk.len() == fields.len() && fields.iter().all(|f| pk.contains(f)) {
        PRIMARY
    } else {
        UNIQUE
    }
}

fn definitions(table: &Value, kind: &str) -> Map<String, Value> {
    let mut schema = Map::new();
    for key in ["uniqueKeys", "foreignKeys"] {
        if (kind == FOREIGN || kind == UNIQUE && key == "uniqueKeys")
            && let Some(value) = table["schema"].get(key)
        {
            schema.insert(key.into(), value.clone());
        }
    }
    crate::diff::normalize_keys(&mut schema);
    schema
}

/// Look in one commit only. A foreign key relies on the previous check of
/// both tables together, including the referenced key's uniqueness.
pub(crate) fn reusable(resources: &[Value], previous: &[Value], table: &Value, kind: &str) -> bool {
    // Partial restore keeps all physical files of the source snapshot.
    reusable_in(resources, previous, table, kind, |_| true)
}

fn reusable_in(
    resources: &[Value],
    previous: &[Value],
    table: &Value,
    kind: &str,
    same: impl Fn(&str) -> bool,
) -> bool {
    let matches = |current: &Value, key: &str| {
        previous
            .iter()
            .find(|p| p["name"] == current["name"] && p.get("schema").is_some())
            .is_some_and(|p| {
                // Older commits could also carry only a primary-key warning.
                (key == PRIMARY
                    || p[UNCHECKED].as_array().is_some_and(|kinds| {
                        kinds.is_empty() || kinds.iter().any(|k| k == UNIQUE || k == FOREIGN)
                    }))
                    && !unchecked(p, key)
                    && current["name"].as_str().is_some_and(&same)
                    && data(p) == data(current)
                    && (kind == UNIQUE
                        || crate::manifest::primary_key(p) == crate::manifest::primary_key(current))
                    && (kind == PRIMARY || definitions(p, kind) == definitions(current, kind))
            })
    };
    matches(table, kind)
        && (kind != FOREIGN
            || list(&table["schema"]["foreignKeys"]).iter().all(|fk| {
                target(resources, table, fk).is_some_and(|other| {
                    let key = target_kind(other, fk);
                    !unchecked(other, key) && matches(other, key)
                })
            }))
}

/// Check all local keys before any references, including cycles and self
/// references. Revisit every unchecked kind on a later commit.
pub async fn check(
    resources: &mut [Value],
    parent: Option<&crate::manifest::Snapshot>,
    sources: &mut Sources<'_>,
) -> Result<()> {
    let previous = parent
        .and_then(|p| p.get("resources"))
        .map_or(&[][..], list);
    let mut errors = Vec::new();
    for kind in KINDS {
        for i in 0..resources.len() {
            let table = &resources[i];
            if !crate::manifest::is_table(table) {
                continue;
            }
            let keys = match kind {
                PRIMARY => {
                    crate::manifest::primary_key(table).map_or(&[][..], std::slice::from_ref)
                }
                UNIQUE => list(&table["schema"]["uniqueKeys"]),
                _ => list(&table["schema"]["foreignKeys"]),
            };
            let missing = if keys.is_empty()
                || reusable_in(resources, previous, table, kind, |name| {
                    parent.is_some_and(|p| {
                        crate::manifest::unchanged(&p.tables, &sources.tables, name)
                    })
                }) {
                false
            } else {
                check_kind(resources, table, kind, keys, sources, &mut errors).await?
            };
            mark(&mut resources[i], kind, missing);
        }
    }
    if !errors.is_empty() {
        bail!(
            "key violations: correct the data or the declaration\n  {}",
            errors.join("\n  ")
        );
    }
    Ok(())
}

/// Return true if any declaration of this kind could not be checked.
async fn check_kind(
    resources: &[Value],
    table: &Value,
    kind: &str,
    keys: &[Value],
    sources: &mut Sources<'_>,
    errors: &mut Vec<String>,
) -> Result<bool> {
    let name = table["name"].as_str().context("table without name")?;
    let label = kind.replace('_', " ");
    let warn = |reason: &str| eprintln!("warning: {label} of table {name} not checked: {reason}");
    if !sources.can_read(table) {
        warn("data files unavailable");
        return Ok(true);
    }
    let mut missing = false;
    for key in keys {
        let other = if kind == FOREIGN {
            let other = target(resources, table, key).context("unknown foreign key target")?;
            if unchecked(other, target_kind(other, key)) {
                warn(&format!("referenced key of {} not checked", other["name"]));
                missing = true;
                continue;
            }
            if !sources.same_location(table, other) {
                warn(&format!(
                    "cannot join local and remote data for {}",
                    other["name"]
                ));
                missing = true;
                continue;
            }
            Some(other)
        } else {
            None
        };
        let source = match sources.of(table).await {
            Ok(source) => source,
            Err(e) => {
                warn(&format!("{e:#}"));
                return Ok(true);
            }
        };
        let result = match other {
            Some(other) => references(source, table, key, other),
            None => violations(source, table, key, kind == PRIMARY),
        };
        match result {
            Ok(found) => errors.extend(found.into_iter().map(|e| format!("{name}: {e}"))),
            Err(e) if unavailable(&e) => {
                warn(&format!("{e:#}"));
                missing = true;
            }
            Err(e) => return Err(e).with_context(|| format!("checking {label} of table {name}")),
        }
    }
    Ok(missing)
}

// DuckDB can open a catalog before it discovers a missing data file. Never
// turn binder, parser or type errors in the validation SQL into a warning.
fn unavailable(error: &anyhow::Error) -> bool {
    let text = error.to_string();
    [
        "IO Error:",
        "HTTP Error:",
        "Permission Error:",
        "deleted rows can be read only through DuckLake",
        "the table has no data files",
    ]
    .iter()
    .any(|prefix| text.starts_with(prefix))
}

fn columns(key: &Value) -> Vec<&str> {
    list(key).iter().filter_map(Value::as_str).collect()
}

fn references(source: &Source, table: &Value, fk: &Value, other: &Value) -> Result<Vec<String>> {
    let left = source.relation(table)?;
    let right = source.relation(other)?;
    let fields = columns(&fk["fields"]);
    let targets = columns(&fk["reference"]["fields"]);
    let present = fields
        .iter()
        .map(|c| format!("src.{} IS NOT NULL", sql_ident(c)))
        .collect::<Vec<_>>()
        .join(" AND ");
    let equality = fields
        .iter()
        .zip(&targets)
        .map(|(a, b)| format!("src.{} = dst.{}", sql_ident(a), sql_ident(b)))
        .collect::<Vec<_>>()
        .join(" AND ");
    let sql = format!(
        "SELECT count(*) FROM {left} AS src ANTI JOIN {right} AS dst ON {equality} WHERE {present}"
    );
    let rows: i64 = source.db.query_row(&sql, [], |r| r.get(0))?;
    if rows == 0 {
        return Ok(vec![]);
    }
    Ok(vec![format!(
        "foreign key ({}) -> {} ({}) unmatched rows: {rows}",
        fields.join(", "),
        other["name"].as_str().unwrap_or_default(),
        targets.join(", ")
    )])
}

fn violations(
    source: &Source,
    resource: &Value,
    key: &Value,
    primary: bool,
) -> Result<Vec<String>> {
    let relation = source.relation(resource)?;
    let columns = columns(key);
    let quoted: Vec<_> = columns.iter().map(|c| sql_ident(c)).collect();
    let shown = columns.join(", ");
    let mut found = Vec::new();
    let empty: Vec<_> = quoted.iter().map(|c| format!("{c} IS NULL")).collect();
    let empty = empty.join(" OR ");
    if primary {
        let count = format!("SELECT count(*) FROM {relation} WHERE {empty}");
        let rows: i64 = source.db.query_row(&count, [], |r| r.get(0))?;
        if rows > 0 {
            found.push(format!("({shown}) is empty in {rows} rows"));
        }
    }
    let list = quoted.join(", ");
    let repeated = source.json(&format!(
        "SELECT to_json({{
             'keys': count(*), 'rows': sum(n),
             'examples': list(key ORDER BY n DESC, key) FILTER (i <= {EXAMPLES})
         }})::VARCHAR FROM (
             SELECT n, key, row_number() OVER (ORDER BY n DESC, key) AS i FROM (
                 SELECT count(*) AS n, concat_ws(', ', {list}) AS key
                 FROM {relation} WHERE NOT ({empty}) GROUP BY {list} HAVING count(*) > 1))"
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::project::Project;
    use crate::sql::sql_string;
    use duckdb::Connection;

    fn pair() -> Vec<Value> {
        vec![
            json!({"name":"child","type": "table","schema":{
                "fields":[{"name":"x"},{"name":"y"}],
                "foreignKeys":[{"fields":["x","y"],"reference":{"resource":"parent","fields":["b","a"]}}]
            }}),
            json!({"name":"parent","type": "table","schema":{
                "fields":[{"name":"a"},{"name":"b"}],"uniqueKeys":[["a","b"]]
            }}),
        ]
    }

    #[test]
    fn reuse_needs_the_same_pair_in_one_snapshot() {
        let mut previous = pair();
        assert!(!reusable(&previous, &previous, &previous[0], FOREIGN));
        previous[0][UNCHECKED] = json!([PRIMARY]);
        assert!(!reusable(&previous, &previous, &previous[0], FOREIGN));
        for t in &mut previous {
            t[UNCHECKED] = json!([]);
        }
        let mut current = previous.clone();
        let kept = |tables: &[Value]| reusable(tables, &previous, &tables[0], FOREIGN);
        assert!(kept(&current));
        let key = &mut current[0]["schema"]["foreignKeys"][0];
        key["fields"] = json!(["y", "x"]);
        key["reference"]["fields"] = json!(["a", "b"]);
        assert!(kept(&current));
        current[0]["schema"]["foreignKeys"][0]["fields"] = json!(["x", "y"]);
        assert!(!kept(&current));
        for changed in ["child", "parent"] {
            assert!(!reusable_in(
                &previous,
                &previous,
                &previous[0],
                FOREIGN,
                |name| name != changed
            ));
        }
        let mut before = previous.clone();
        mark(&mut before[1], UNIQUE, true);
        assert!(!reusable(&previous, &before, &previous[0], FOREIGN));
        assert!(!kept(&before));
    }

    #[tokio::test]
    async fn nullable_composite_keys_and_rechecking_missing_data() -> Result<()> {
        let tmp = tempfile::tempdir()?;
        let project = Project {
            root: tmp.path().to_owned(),
        };
        let mut sources = Sources::new(&project, None, None);
        sources.set_tables(
            ["child", "parent", "a", "b"]
                .into_iter()
                .map(|name| {
                    (
                        name.into(),
                        vec![
                            serde_json::from_value(json!({"path":format!("{name}.parquet")}))
                                .unwrap(),
                        ],
                    )
                })
                .collect(),
        );
        let db = Connection::open_in_memory()?;
        crate::profile::load(&db, "parquet")?;
        let write = |name: &str, sql: &str| {
            let path = project.root.join(format!("{name}.parquet"));
            db.execute_batch(&format!(
                "COPY ({sql}) TO {} (FORMAT PARQUET)",
                sql_string(&path.to_string_lossy())
            ))
        };
        let mut tables = pair();
        write(
            "child",
            "SELECT * FROM (VALUES (2,1),(3,NULL),(NULL,4)) t(x,y)",
        )?;
        check(&mut tables, None, &mut sources).await?;
        assert_eq!(tables[0][UNCHECKED], json!([FOREIGN]));
        assert_eq!(tables[1][UNCHECKED], json!([UNIQUE]));
        let previous = crate::manifest::Snapshot {
            descriptor: json!({"resources":tables}).as_object().unwrap().clone(),
            tables: (*sources.tables).clone(),
        };
        write(
            "parent",
            "SELECT * FROM (VALUES (1,2),(1,NULL),(1,NULL)) t(a,b)",
        )?;
        check(&mut tables, Some(&previous), &mut sources).await?;
        assert!(tables.iter().all(|r| r[UNCHECKED] == json!([])));
        let previous = crate::manifest::Snapshot {
            descriptor: json!({"resources":tables}).as_object().unwrap().clone(),
            tables: (*sources.tables).clone(),
        };
        write("changed", "SELECT * FROM (VALUES (1,3)) t(a,b)")?;
        std::sync::Arc::make_mut(&mut sources.tables)
            .get_mut("parent")
            .unwrap()[0]
            .file
            .path = "changed.parquet".into();
        let err = check(&mut tables, Some(&previous), &mut sources)
            .await
            .unwrap_err();
        assert!(
            err.to_string()
                .contains("child: foreign key (x, y) -> parent (b, a) unmatched rows: 1"),
            "{err}"
        );
        write("duplicate", "SELECT * FROM (VALUES (1,2),(1,2)) t(a,b)")?;
        std::sync::Arc::make_mut(&mut sources.tables)
            .get_mut("parent")
            .unwrap()[0]
            .file
            .path = "duplicate.parquet".into();
        let err = check(&mut tables, None, &mut sources).await.unwrap_err();
        assert!(
            err.to_string().contains("(a, b) repeat, in 2 rows"),
            "{err}"
        );
        tables[1]["schema"]["uniqueKeys"] = json!([["absent"]]);
        let err = check(&mut tables, None, &mut sources).await.unwrap_err();
        assert!(err.to_string().contains("checking unique keys"), "{err}");
        Ok(())
    }

    #[tokio::test]
    async fn cycles_and_self_references_use_the_same_snapshot() -> Result<()> {
        let tmp = tempfile::tempdir()?;
        let project = Project {
            root: tmp.path().to_owned(),
        };
        let mut sources = Sources::new(&project, None, None);
        sources.set_tables(
            ["child", "parent", "a", "b"]
                .into_iter()
                .map(|name| {
                    (
                        name.into(),
                        vec![
                            serde_json::from_value(json!({"path":format!("{name}.parquet")}))
                                .unwrap(),
                        ],
                    )
                })
                .collect(),
        );
        let db = Connection::open_in_memory()?;
        crate::profile::load(&db, "parquet")?;
        let mut tables = Vec::new();
        for (name, other) in [("a", "b"), ("b", "a")] {
            let file = format!("{name}.parquet");
            let path = project.root.join(&file);
            db.execute_batch(&format!(
                "COPY (SELECT 1 AS id, 1 AS parent_id) TO {} (FORMAT PARQUET)",
                sql_string(&path.to_string_lossy())
            ))?;
            tables.push(json!({"name":name,"type": "table","schema":{
                "primaryKey":["id"],
                "fields":[{"name":"id"},{"name":"parent_id"}],
                "foreignKeys":[
                    {"fields":["parent_id"],"reference":{"fields":["id"]}},
                    {"fields":["parent_id"],"reference":{"resource":other,"fields":["id"]}}
                ]
            }}));
        }
        check(&mut tables, None, &mut sources).await?;
        assert!(tables.iter().all(|r| r[UNCHECKED] == json!([])));
        Ok(())
    }

    #[test]
    fn marking_is_ordered_and_preserves_other_kinds() {
        let mut table = json!({});
        for kind in [FOREIGN, PRIMARY, UNIQUE, UNIQUE] {
            mark(&mut table, kind, true);
        }
        assert_eq!(table[UNCHECKED], json!(KINDS));
        mark(&mut table, UNIQUE, false);
        assert_eq!(table[UNCHECKED], json!([PRIMARY, FOREIGN]));
        mark(&mut table, FOREIGN, false);
        mark(&mut table, PRIMARY, false);
        assert!(table.get(UNCHECKED).is_none());
    }
}
