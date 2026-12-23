//! Project checked descriptions into ordinary, content-addressed Parquet tables.
use crate::{add::sql_string, package::sha256_file};
use anyhow::{Context, Result, ensure};
use duckdb::{Connection, appender_params_from_iter, types::Value as Cell};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use std::{fs, path::Path};

type Subjects = BTreeMap<String, Value>;
type Rows = BTreeMap<&'static str, Vec<Value>>;

// Column order also assigns the Iceberg field IDs, starting at 1. Keep the
// nullable title_reading and sql columns for readers of the existing layout.
const TABLES: &[(&str, &[&str])] = &[
    ("dataset", &["key", "value"]),
    ("schemas", &["schema_name", "hidden"]),
    (
        "tables",
        &[
            "schema_name",
            "table_name",
            "hidden",
            "temporal_start",
            "temporal_end",
            "sql",
            "source_path",
        ],
    ),
    (
        "columns",
        &[
            "schema_name",
            "table_name",
            "column_name",
            "key_position",
            "entity",
            "dimension",
            "granularity",
            "asset",
        ],
    ),
    (
        "metrics",
        &[
            "schema_name",
            "table_name",
            "metric_name",
            "agg",
            "expr",
            "description",
        ],
    ),
    (
        "descriptions",
        &[
            "schema_name",
            "table_name",
            "column_name",
            "language",
            "title",
            "title_reading",
            "description",
        ],
    ),
    (
        "topics",
        &[
            "schema_name",
            "table_name",
            "column_name",
            "language",
            "topic",
        ],
    ),
    (
        "synonyms",
        &[
            "schema_name",
            "table_name",
            "column_name",
            "language",
            "synonym",
        ],
    ),
    (
        "licenses",
        &[
            "id",
            "url",
            "title",
            "commercial_use",
            "share_alike",
            "attribution_required",
        ],
    ),
    (
        "table_licenses",
        &["schema_name", "table_name", "license_id", "position"],
    ),
    ("sources", &["id", "title", "url"]),
    (
        "table_sources",
        &["schema_name", "table_name", "source_id", "position"],
    ),
    ("contributors", &["id", "title", "url", "position"]),
    ("contributor_roles", &["contributor_id", "role"]),
    (
        "table_areas",
        &["schema_name", "table_name", "area", "position"],
    ),
    ("files", &["path", "sha256", "bytes", "media_type"]),
];

fn types(column: &str) -> (&'static str, &'static str, &'static str) {
    match column {
        "hidden" | "asset" | "commercial_use" | "share_alike" | "attribution_required" => {
            ("BOOLEAN", "boolean", "boolean")
        }
        "key_position" | "position" => ("INTEGER", "integer", "int"),
        "bytes" => ("BIGINT", "integer", "long"),
        _ => ("VARCHAR", "string", "string"),
    }
}

fn array(v: &Value) -> &[Value] {
    v.as_array().map_or(&[], Vec::as_slice)
}

fn distinct(v: &Value) -> impl Iterator<Item = &str> {
    let mut seen = BTreeSet::new();
    array(v)
        .iter()
        .filter_map(Value::as_str)
        .filter(move |s| seen.insert(*s))
}

fn describe(rows: &mut Rows, v: &Value, s: &str, t: &str, c: &str) {
    let languages: BTreeSet<_> = ["title", "description"]
        .into_iter()
        .filter_map(|k| v[k].as_object())
        .flat_map(|m| m.keys())
        .collect();
    for lang in languages {
        rows.entry("descriptions").or_default().push(json!([
            s,
            t,
            c,
            lang,
            v["title"][lang],
            null,
            v["description"][lang]
        ]));
    }
    for key in ["topics", "synonyms"] {
        for (lang, words) in v[key].as_object().into_iter().flatten() {
            for word in distinct(words) {
                rows.entry(key)
                    .or_default()
                    .push(json!([s, t, c, lang, word]));
            }
        }
    }
}

fn coverage(v: &Value, key: &str) -> Option<String> {
    match &v["temporal_coverage"][key] {
        Value::String(s) if !s.is_empty() => Some(s.clone()),
        Value::Number(n) => Some(n.to_string()),
        _ => None,
    }
}

fn relations(rows: &mut Rows, v: &Value, s: &str, t: &str) {
    for (key, name) in [("licenses", "table_licenses"), ("sources", "table_sources")] {
        for (i, item) in array(&v[key]).iter().enumerate() {
            rows.entry(name)
                .or_default()
                .push(json!([s, t, item["id"], i]));
        }
    }
    for (i, area) in distinct(&v["spatial_coverage"]).enumerate() {
        rows.entry("table_areas")
            .or_default()
            .push(json!([s, t, area, i]));
    }
}

fn table(rows: &mut Rows, v: &Value, s: &str, t: &str, hidden: bool) -> Result<()> {
    rows.entry("tables").or_default().push(json!([
        s,
        t,
        hidden,
        coverage(v, "start"),
        coverage(v, "end"),
        null,
        v["source_path"]
    ]));
    describe(rows, v, s, t, "");
    relations(rows, v, s, t);
    let keys = array(&v["primary_key"]);
    let mut columns = BTreeMap::new();
    for col in array(&v["columns"]) {
        columns.insert(col["name"].as_str().context("missing column name")?, col);
    }
    for key in keys.iter().filter_map(Value::as_str) {
        columns.entry(key).or_insert(&Value::Null);
    }
    for (name, col) in columns {
        let position = keys.iter().position(|k| k == name);
        let asset = col["asset"] == true;
        if position.is_none()
            && !asset
            && [
                "entity",
                "dimension",
                "granularity",
                "title",
                "description",
                "topics",
                "synonyms",
            ]
            .iter()
            .all(|k| col[*k].is_null())
        {
            continue;
        }
        rows.entry("columns").or_default().push(json!([
            s,
            t,
            name,
            position,
            col["entity"],
            col["dimension"],
            col["granularity"],
            asset
        ]));
        describe(rows, col, s, t, name);
    }
    for m in array(&v["metrics"]) {
        rows.entry("metrics").or_default().push(json!([
            s,
            t,
            m["name"],
            m["agg"],
            m["expr"],
            m["description"]
        ]));
    }
    Ok(())
}

fn collect(dataset: &Value, schemas: &Subjects, tables: &Subjects) -> Result<Rows> {
    let mut rows = Rows::new();
    for key in [
        "name",
        "language",
        "homepage",
        "repository",
        "update_frequency",
        "image",
    ] {
        if let Some(value) = dataset[key].as_str().filter(|s| !s.is_empty()) {
            rows.entry("dataset").or_default().push(json!([key, value]));
        }
    }
    for key in ["start", "end"] {
        if let Some(value) = coverage(dataset, key) {
            rows.entry("dataset")
                .or_default()
                .push(json!([format!("temporal_{key}"), value]));
        }
    }
    describe(&mut rows, dataset, "", "", "");
    relations(&mut rows, dataset, "", "");
    for (i, c) in array(&dataset["contributors"]).iter().enumerate() {
        rows.entry("contributors")
            .or_default()
            .push(json!([c["id"], c["title"], c["url"], i]));
        for role in distinct(&c["roles"]) {
            rows.entry("contributor_roles")
                .or_default()
                .push(json!([c["id"], role]));
        }
    }
    // An ID may appear on the dataset and on any number of tables.
    for key in ["licenses", "sources"] {
        let mut entries = BTreeMap::new();
        for record in std::iter::once(dataset).chain(tables.values()) {
            for e in array(&record[key]) {
                entries.insert(e["id"].as_str().context("missing reference id")?, e);
            }
        }
        for (id, e) in entries {
            let row = if key == "licenses" {
                json!([
                    id,
                    e["url"],
                    e["title"],
                    e["commercial_use"],
                    e["share_alike"],
                    e["attribution_required"]
                ])
            } else {
                json!([id, e["title"], e["url"]])
            };
            rows.entry(key).or_default().push(row);
        }
    }
    let mut names: BTreeSet<_> = schemas.keys().map(String::as_str).collect();
    for (name, v) in tables {
        let (s, t) = name.split_once('.').context("expected schema.table")?;
        names.insert(s);
        table(&mut rows, v, s, t, hidden(dataset, schemas.get(s), v))?;
    }
    for name in names {
        let v = schemas.get(name).unwrap_or(&Value::Null);
        rows.entry("schemas")
            .or_default()
            .push(json!([name, v["hidden"]]));
        describe(&mut rows, v, name, "", "");
    }
    Ok(rows)
}

/// Whether listings leave a table out. Hidden tables stay queryable.
pub fn hidden(dataset: &Value, schema: Option<&Value>, table: &Value) -> bool {
    let schema_hidden = schema.and_then(|schema| schema["hidden"].as_bool());
    // Physical relations without an author description stay queryable.
    let described = table.as_object().is_some_and(|o| {
        o.keys()
            .any(|k| !matches!(k.as_str(), "table" | "materialized" | "source_path"))
    });
    // A hidden schema hides every table, even an explicitly visible one.
    schema_hidden == Some(true)
        || table["hidden"]
            .as_bool()
            .or(schema_hidden)
            .unwrap_or(dataset["fdl:undescribed"] == "hidden" && !described)
}

fn cell(v: &Value) -> Result<Cell> {
    match v {
        Value::Null => Ok(Cell::Null),
        Value::Bool(b) => Ok(Cell::Boolean(*b)),
        Value::Number(n) => Ok(Cell::Int(i32::try_from(
            n.as_u64().context("invalid position")?,
        )?)),
        Value::String(s) => Ok(Cell::Text(s.clone())),
        _ => anyhow::bail!("expected a scalar metadata value"),
    }
}

fn parquet(
    db: &Connection,
    root: &Path,
    name: &str,
    columns: &[&str],
    rows: Vec<Value>,
) -> Result<Value> {
    let mut fields = Vec::new();
    let mut definitions = Vec::new();
    let mut ids = Vec::new();
    for (i, column) in columns.iter().enumerate() {
        let (duck, kind, iceberg) = types(column);
        let id = i + 1;
        definitions.push(format!("\"{column}\" {duck}"));
        ids.push(format!("'{column}': {id}"));
        fields.push(json!({"name":column,"type":kind,"fdl:id":id,"fdl:type":iceberg}));
    }
    db.execute_batch(&format!("CREATE TABLE {name} ({})", definitions.join(", ")))?;
    {
        let mut app = db.appender(name)?;
        for row in rows {
            let values = array(&row).iter().map(cell).collect::<Result<Vec<_>>>()?;
            ensure!(values.len() == columns.len(), "invalid _meta.{name} row");
            app.append_row(appender_params_from_iter(values))?;
        }
        app.flush()?;
    }
    let tmp = root.join(format!("tables/_meta/{}.tmp", uuid::Uuid::now_v7()));
    let result = (|| -> Result<String> {
        db.execute_batch(&format!(
            "COPY {name} TO {} (FORMAT parquet, FIELD_IDS {{{}}})",
            sql_string(&tmp.display().to_string()),
            ids.join(", ")
        ))?;
        let hash = sha256_file(&tmp)?;
        let relative = format!("tables/_meta/{hash}.parquet");
        let path = root.join(&relative);
        if path.exists() {
            ensure!(
                sha256_file(&path)? == hash,
                "corrupted metadata file {relative}"
            );
        } else {
            fs::rename(&tmp, path)?;
        }
        Ok(relative)
    })();
    let _ = fs::remove_file(tmp);
    Ok(json!({
        "name":format!("_meta.{name}"), "path":[result?],
        "format":"parquet","mediatype":"application/vnd.apache.parquet",
        "schema":{"fields":fields}
    }))
}

pub fn write(
    root: &Path,
    dataset: &Value,
    schemas: &Subjects,
    tables: &Subjects,
) -> Result<Vec<Value>> {
    let mut rows = collect(dataset, schemas, tables)?;
    fs::create_dir_all(root.join("tables/_meta"))?;
    let db = Connection::open_in_memory()?;
    db.execute_batch("SET threads=1")?;
    TABLES
        .iter()
        .map(|&(name, columns)| {
            parquet(
                &db,
                root,
                name,
                columns,
                rows.remove(name).unwrap_or_default(),
            )
            .with_context(|| format!("writing _meta.{name}"))
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn undescribed_tables_are_visible_by_default() -> Result<()> {
        let tables = Subjects::from([(
            "s.t".into(),
            json!({"table":"s.t","materialized":"table","source_path":"t.sql"}),
        )]);
        let schemas = Subjects::new();
        let rows = collect(&json!({}), &schemas, &tables)?;
        assert_eq!(rows["tables"][0][2], false);
        let rows = collect(&json!({"fdl:undescribed":"hidden"}), &schemas, &tables)?;
        assert_eq!(rows["tables"][0][2], true);
        Ok(())
    }

    #[test]
    fn explicit_visibility_takes_precedence() -> Result<()> {
        let schemas = Subjects::from([
            ("public".into(), json!({"hidden":false})),
            ("private".into(), json!({"hidden":true})),
        ]);
        for (name, record, expected) in [
            ("s.t", json!({"hidden":false}), false),
            ("s.t", json!({"title":{"en":"Title"}}), false),
            ("private.t", json!({"hidden":false}), true),
            ("public.t", json!({}), false),
            ("public.t", json!({"hidden":true}), true),
        ] {
            let tables = Subjects::from([(name.into(), record)]);
            let rows = collect(&json!({"fdl:undescribed":"hidden"}), &schemas, &tables)?;
            assert_eq!(rows["tables"][0][2], expected, "{name}");
        }
        Ok(())
    }

    #[test]
    fn projects_all_levels_with_hidden_inheritance_and_key_only_columns() -> Result<()> {
        let dataset = json!({"name":"example","temporal_coverage":{"start":2020},
            "title":{"en":"Example","ja":"例"},"description":{"ja":"説明"},
            "topics":{"en":["water","water"]},"spatial_coverage":["JP","JP","DE"],
            "licenses":[{"id":"a","commercial_use":false}],"sources":[{"id":"b","title":"B"}],
            "contributors":[{"id":"c","title":"C","roles":["owner","user"]}]});
        let schemas =
            Subjects::from([("s".into(), json!({"hidden":true,"title":{"en":"Schema"}}))]);
        let tables = Subjects::from([
            (
                "s.t".into(),
                json!({"hidden":false,"source_path":"t.sql","primary_key":["k","id"],
                "columns":[{"name":"id","entity":"city","synonyms":{"ja":["コード"]}},{"name":"omit"},{"name":"photo","asset":true}],
                "metrics":[{"name":"total","agg":"sum","expr":"x"}],
                "licenses":[{"id":"a","commercial_use":false}],"sources":[{"id":"b","title":"B"}]}),
            ),
            ("s.hidden".into(), json!({})),
            ("other.skip".into(), json!({})),
            ("main.visible".into(), json!({"guide":"Guide"})),
        ]);
        let rows = collect(&dataset, &schemas, &tables)?;
        assert!(rows["dataset"].contains(&json!(["temporal_start", "2020"])));
        assert!(rows["descriptions"].contains(&json!(["", "", "", "ja", "例", null, "説明"])));
        assert!(rows["descriptions"].contains(&json!(["s", "", "", "en", "Schema", null, null])));
        assert_eq!(rows["topics"].len(), 1);
        assert_eq!(rows["table_areas"][1], json!(["", "", "DE", 1]));
        assert_eq!(rows["contributor_roles"].len(), 2);
        assert_eq!(
            rows["licenses"],
            [json!(["a", null, null, false, null, null])]
        );
        assert_eq!(rows["sources"], [json!(["b", "B", null])]);
        assert_eq!(rows["table_licenses"].len(), 2);
        assert_eq!(rows["table_sources"].len(), 2);
        assert_eq!(
            rows["schemas"],
            [
                json!(["main", null]),
                json!(["other", null]),
                json!(["s", true])
            ]
        );
        assert_eq!(rows["tables"].len(), 4);
        assert!(rows["tables"].contains(&json!(["other", "skip", false, null, null, null, null])));
        assert!(rows["tables"].contains(&json!(["s", "t", true, null, null, null, "t.sql"])));
        assert_eq!(
            rows["columns"],
            [
                json!(["s", "t", "id", 1, "city", null, null, false]),
                json!(["s", "t", "k", 0, null, null, null, false]),
                json!(["s", "t", "photo", null, null, null, null, true]),
            ]
        );
        assert_eq!(rows["synonyms"][0], json!(["s", "t", "id", "ja", "コード"]));
        assert_eq!(
            rows["metrics"][0],
            json!(["s", "t", "total", "sum", "x", null])
        );
        Ok(())
    }

    #[test]
    fn parquet_is_repeatable_and_keeps_empty_tables() -> Result<()> {
        let tmp = tempfile::tempdir()?;
        let generate = |name: &str| {
            write(
                tmp.path(),
                &json!({"name":name}),
                &Subjects::new(),
                &Subjects::new(),
            )
        };
        let resources = generate("first")?;
        assert_eq!(resources.len(), 16);
        assert_eq!(resources, generate("first")?);
        assert_ne!(resources[0], generate("next")?[0]);
        let db = Connection::open_in_memory()?;
        for r in resources {
            let path = tmp.path().join(r["path"][0].as_str().unwrap());
            let count: i64 = db.query_row(
                "SELECT count(*) FROM read_parquet(?)",
                [path.display().to_string()],
                |row| row.get(0),
            )?;
            assert_eq!(count, i64::from(r["name"] == "_meta.dataset"));
        }
        Ok(())
    }
}
