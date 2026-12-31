//! Source description vocabulary and package-wide identifier resolution.

use jsonschema::{Resource, Validator, error::ValidationErrorKind};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::sync::LazyLock;

const DATASET: &str = include_str!("../../schemas/v2/dataset.json");
const SCHEMA_SRC: &str = include_str!("../../schemas/v2/schema.json");
const TABLE_SRC: &str = include_str!("../../schemas/v2/table.json");
const MANIFEST_SRC: &str = include_str!("../../schemas/v2/manifest.json");
const LOCK_SRC: &str = include_str!("../../schemas/v2/lock.json");

fn compile(schema: &str) -> Validator {
    let source: Value = serde_json::from_str(schema).unwrap();
    let mut options = jsonschema::options()
        .should_validate_formats(true)
        .with_format("bcp47", |tag: &str| {
            language_tags::LanguageTag::parse(tag).is_ok_and(|parsed| parsed.validate().is_ok())
        });
    for bundled in [DATASET, SCHEMA_SRC, TABLE_SRC, MANIFEST_SRC, LOCK_SRC] {
        let doc: Value = serde_json::from_str(bundled).unwrap();
        if doc["$id"] != source["$id"] {
            let id = doc["$id"].as_str().unwrap().to_owned();
            options = options.with_resource(id, Resource::from_contents(doc).unwrap());
        }
    }
    options.build(&source).expect("valid bundled schema")
}

static MANIFEST: LazyLock<Validator> = LazyLock::new(|| compile(MANIFEST_SRC));
// Only writers enforce the reserved namespace. Readers may encounter
// extensions from newer producers.
pub(super) fn check_table_keys(table: &serde_json::Map<String, Value>) -> anyhow::Result<()> {
    static PROPERTIES: LazyLock<Value> = LazyLock::new(|| {
        let schema: Value = serde_json::from_str(MANIFEST_SRC).unwrap();
        schema["$defs"]["tableResource"]["properties"].clone()
    });
    for key in table.keys().filter(|k| k.starts_with("fdl:")) {
        anyhow::ensure!(
            PROPERTIES.get(key).is_some(),
            "unsupported FDL table property {key}"
        );
    }
    Ok(())
}

static LOCK: LazyLock<Validator> = LazyLock::new(|| compile(LOCK_SRC));
static RESOURCE: LazyLock<Validator> = LazyLock::new(|| {
    // Source table resource before normalization (accepts unqualified names,
    // shorthand inline metadata, and legacy string primaryKey/foreignKeys).
    let schema = json!({
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://fdl.queria.io/schemas/v2/internal-source-resource.json",
        "type": "object",
        "required": ["name", "schema"],
        "additionalProperties": true,
        "properties": {
            "name": { "type": "string", "minLength": 1 },
            "schema": {
                "type": "object",
                "required": ["fields"],
                "additionalProperties": true,
                "properties": {
                    "fields": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["name", "type"],
                            "additionalProperties": true,
                            "properties": {
                                "name": { "type": "string", "minLength": 1 },
                                "type": { "type": "string" }
                            }
                        }
                    }
                }
            }
        }
    });
    compile(&schema.to_string())
});
static ROOT: LazyLock<Validator> = LazyLock::new(|| compile(DATASET));
static SCHEMA: LazyLock<Validator> = LazyLock::new(|| compile(SCHEMA_SRC));
static TABLE: LazyLock<Validator> = LazyLock::new(|| compile(TABLE_SRC));
static LICENSES: LazyLock<Value> =
    LazyLock::new(|| serde_json::from_str(include_str!("../../schemas/licenses.json")).unwrap());

fn items<'a>(value: &'a Value, key: &str) -> &'a [Value] {
    value
        .get(key)
        .and_then(Value::as_array)
        .map_or(&[], Vec::as_slice)
}

pub fn validate(kind: &str, value: &Value, errors: &mut Vec<String>, warnings: &mut Vec<String>) {
    let schema = match kind {
        "dataset" => &*ROOT,
        "manifest" => &*MANIFEST,
        "lock" => &*LOCK,
        "resource" => &*RESOURCE,
        "schema" => &*SCHEMA,
        "table" => &*TABLE,
        _ => unreachable!("unknown description kind"),
    };
    for err in schema.iter_errors(value) {
        let path = &err.instance_path;
        match &err.kind {
            ValidationErrorKind::AdditionalProperties { unexpected } => {
                for key in unexpected {
                    errors.push(format!("{path}/{key}: unknown property"));
                }
            }
            ValidationErrorKind::Required { property } => {
                errors.push(format!(
                    "{path}/{}: required property missing",
                    property.as_str().unwrap_or_default()
                ));
            }
            _ => errors.push(format!("{path}: {err}")),
        }
    }
    if matches!(kind, "manifest" | "resource" | "lock") {
        return;
    }
    let mut contributors = BTreeMap::new();
    for (i, person) in items(value, "contributors").iter().enumerate() {
        if let Some(id) = person["id"].as_str()
            && let Some(previous) = contributors.insert(id, i)
        {
            errors.push(format!(
                "/contributors/{i}/id: duplicate contributor {id} (also /contributors/{previous}/id)"
            ));
        }
    }
    let mut names = BTreeMap::new();
    for (i, entity) in items(value, "entities").iter().enumerate() {
        let former = items(entity, "former_names").iter();
        for name in former.chain([&entity["name"]]).filter_map(Value::as_str) {
            if let Some(previous) = names.insert(name, i) {
                errors.push(format!(
                    "/entities/{i}: duplicate entity {name} (also /entities/{previous})"
                ));
            }
        }
        if let Some(pattern) = entity["pattern"].as_str()
            && regex::Regex::new(pattern).is_err()
        {
            errors.push(format!(
                "/entities/{i}/pattern: not a regular expression: {pattern}"
            ));
        }
    }
    for (i, metric) in items(value, "metrics").iter().enumerate() {
        if metric.get("agg").is_none() {
            warnings.push(format!(
                "/metrics/{i}: metric {} has no agg",
                metric["name"]
            ));
        }
    }
}

/// Give each column one `role`, from the properties that only one role has.
pub fn roles(table: &mut Value) -> Vec<String> {
    let mut errors = vec![];
    let columns = table.get_mut("columns").and_then(Value::as_array_mut);
    for (i, column) in columns.into_iter().flatten().enumerate() {
        let Some(column) = column.as_object_mut() else {
            continue;
        };
        let dimension = column.shift_remove("dimension");
        let given = column.get("role").and_then(Value::as_str);
        let mut implied: Vec<_> = [
            ("entity", "entity"),
            ("form", "entity"),
            ("granularity", "time"),
            ("unit", "measure"),
            ("aggregate", "measure"),
        ]
        .into_iter()
        .filter(|(key, _)| column.contains_key(*key))
        .collect();
        match dimension.as_ref().and_then(Value::as_str) {
            Some("time") => implied.push(("dimension", "time")),
            // Both used to be given for an identifier with few values.
            Some("categorical") if !column.contains_key("entity") => {
                implied.push(("dimension", "category"));
            }
            _ => {}
        }
        let Some(role) = given.or(implied.first().map(|(_, role)| *role)) else {
            continue;
        };
        for (key, other) in implied.iter().filter(|(_, other)| *other != role) {
            errors.push(format!(
                "/columns/{i}/{key}: for the role {other}, but the role of the column is {role}"
            ));
        }
        if role == "entity" && !column.contains_key("entity") {
            errors.push(format!("/columns/{i}/entity: required for the role entity"));
        }
        let role = json!(role);
        column.insert("role".into(), role);
    }
    errors
}

/// The identifiers of the columns, each with the number of columns that have it.
pub fn entities(value: &Value) -> BTreeMap<&str, usize> {
    let mut out = BTreeMap::new();
    for name in items(value, "columns")
        .iter()
        .filter_map(|col| col["entity"].as_str())
    {
        *out.entry(name).or_default() += 1;
    }
    out
}

/// Whether an entity says what the identifier is, rather than only which table lists it.
pub fn describes(entity: &Value) -> bool {
    entity["register"].is_null()
        || entity
            .as_object()
            .is_some_and(|e| e.keys().any(|k| !matches!(k.as_str(), "name" | "register")))
}

fn present(value: &Value) -> bool {
    !value.is_null() && value.as_str() != Some("") && !value.as_array().is_some_and(Vec::is_empty)
}

fn normalize_fields(value: &mut Value, language: &str) {
    let Some(record) = value.as_object_mut() else {
        return;
    };
    // Canonicalize legacy `topics` alias into `keywords`.
    if !record.contains_key("keywords")
        && let Some(topics) = record.shift_remove("topics")
    {
        record.insert("keywords".into(), topics);
    }
    for key in ["title", "description", "keywords", "synonyms", "unit"] {
        if let Some(field) = record.get_mut(key) {
            if let Some(map) = field.as_object_mut() {
                map.retain(|_, v| present(v));
                if map.is_empty() {
                    record.remove(key);
                }
            } else if present(field) {
                *field = json!({(language):field.take()});
            } else {
                record.remove(key);
            }
        }
    }
}

pub fn normalize(kind: &str, value: &mut Value, language: &str) {
    normalize_fields(value, language);
    if kind == "table"
        && let Some(columns) = value.get_mut("columns").and_then(Value::as_array_mut)
    {
        for column in columns {
            normalize_fields(column, language);
        }
    }
    if kind == "dataset"
        && let Some(entities) = value.get_mut("entities").and_then(Value::as_array_mut)
    {
        for entity in entities {
            normalize_fields(entity, language);
        }
    }
}

/// An id-only record or a partial definition may refer to a more complete one.
fn subset(entry: &Value, other: &Value) -> bool {
    entry
        .as_object()
        .is_some_and(|fields| fields.iter().all(|(k, v)| other.get(k) == Some(v)))
}

pub fn resolve_key(
    key: &str,
    records: &mut [(&str, &mut Value)],
    errors: &mut Vec<String>,
    warnings: &mut Vec<String>,
) {
    let mut definitions: BTreeMap<String, (Value, String)> = BTreeMap::new();
    for (origin, record) in records.iter() {
        for (i, entry) in items(record, key).iter().enumerate() {
            let Some(id) = entry["id"].as_str() else {
                continue;
            };
            let here = format!("{origin}/{key}/{i}");
            if let Some((other, there)) = definitions.get(id)
                && !subset(other, entry)
            {
                if !subset(entry, other) {
                    errors.push(format!(
                        "{here}: conflicting definitions of {id} (also {there})"
                    ));
                }
                continue;
            }
            definitions.insert(id.to_owned(), (entry.clone(), here));
        }
    }
    for (origin, record) in records.iter_mut() {
        let Some(list) = record.get_mut(key).and_then(Value::as_array_mut) else {
            continue;
        };
        for (i, entry) in list.iter_mut().enumerate() {
            let Some(id) = entry.as_str().or_else(|| entry["id"].as_str()) else {
                continue;
            };
            let mut resolved = if let Some((v, _)) = definitions.get(id) {
                v.clone()
            } else {
                if key == "sources" {
                    errors.push(format!("{origin}/{key}/{i}: undefined source {id}"));
                }
                json!({"id":id})
            };
            if key == "licenses"
                && let Some(known) = LICENSES.get(id)
            {
                let mut canonical = known.clone();
                canonical["id"] = json!(id);
                if !subset(&resolved, &canonical) {
                    warnings.push(format!(
                        "{origin}/{key}/{i}: using standard terms for known license {id}"
                    ));
                }
                resolved = canonical;
            }
            *entry = resolved;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn resolve(
        records: &mut [(&str, &mut Value)],
        errors: &mut Vec<String>,
        warnings: &mut Vec<String>,
    ) {
        for key in ["licenses", "sources"] {
            resolve_key(key, records, errors, warnings);
        }
    }
    fn check(kind: &str, record: &Value) -> Vec<String> {
        let mut errors = Vec::new();
        validate(kind, record, &mut errors, &mut Vec::new());
        errors
    }

    fn cases(kind: &str, mut record: Value, cases: &[(&str, Value, Value)]) {
        for (key, good, bad) in cases {
            record[key] = good.clone();
            assert_eq!(check(kind, &record), Vec::<String>::new(), "{record}");
            record[key] = bad.clone();
            assert!(!check(kind, &record).is_empty(), "{record}");
            record.as_object_mut().unwrap().remove(*key);
        }
    }

    #[test]
    fn language_tags_and_calendar_dates() {
        cases(
            "dataset",
            json!({"name":"_custom"}),
            &[
                ("language", json!("zh-Hant-TW"), json!("en-a-foo-a-bar")),
                (
                    "description",
                    json!({"en-GB":"a"}),
                    json!({"de-1901-1901":"b"}),
                ),
                (
                    "temporal_coverage",
                    json!({"start":"2024-02-29"}),
                    json!({"start":"2023-02-29"}),
                ),
                (
                    "repository",
                    json!("https://example.com/repo"),
                    json!("bad url"),
                ),
            ],
        );
    }

    #[test]
    fn undescribed_accepts_only_hidden() {
        for bad in [json!("visible"), json!(true), Value::Null, json!([])] {
            cases(
                "dataset",
                json!({"name":"sample"}),
                &[("fdl:undescribed", json!("hidden"), bad)],
            );
        }
    }

    #[test]
    fn dataset_vocabulary() {
        cases(
            "dataset",
            json!({"name":"sample"}),
            &[
                (
                    "$schema",
                    json!("https://fdl.queria.io/schemas/v2/dataset.json"),
                    json!("wrong"),
                ),
                ("title", json!({"zh-Hant":"資料"}), json!({"en_US":"bad"})),
                ("description", json!("text"), json!({})),
                ("language", json!("ja-JP"), json!("en_US")),
                ("keywords", json!({"en":["word"]}), json!({"en":[]})),
                ("topics", json!({"en":["word"]}), json!({"en":[]})),
                ("synonyms", json!(["one"]), json!("one")),
                (
                    "homepage",
                    json!("https://example.org/"),
                    json!({"en":"url"}),
                ),
                ("update_frequency", json!("quarterly"), json!("twice")),
                (
                    "licenses",
                    json!(["MIT",{"id":"x"}]),
                    json!([{"title":"blank"}]),
                ),
                (
                    "sources",
                    json!([{"id":"a","title":"A"}]),
                    json!([{"id":""}]),
                ),
                ("contributors", json!([{"id":"a"}]), json!([{}])),
                (
                    "contributors",
                    json!([{"id":"a"},{"id":"b"}]),
                    json!([{"id":"a"},{"id":"a"}]),
                ),
                (
                    "contributors",
                    json!([{"id":"x","roles":["rightsHolder","owner"]}]),
                    json!([{"id":"x","roles":["writer"]}]),
                ),
                (
                    "contributors",
                    json!([{"id":"x","roles":["author"]}]),
                    json!([{"id":"x","roles":["author","author"]}]),
                ),
                (
                    "spatial_coverage",
                    json!(["JP", "JP-13", "131016"]),
                    json!(["JP-1234"]),
                ),
                (
                    "spatial_coverage",
                    json!(["001", "003", "150", "EU"]),
                    json!(["392"]),
                ),
                ("spatial_coverage", json!(["419"]), json!(["199"])),
                (
                    "temporal_coverage",
                    json!({"start":2020,"end":"2023-01-31"}),
                    json!({"end":"2023-01-32"}),
                ),
                (
                    "temporal_coverage",
                    json!({"start":"2020-11","end":null}),
                    json!({"start":"2020-13"}),
                ),
                (
                    "entities",
                    json!([{"name":"a.b","title":"B","former_names":["b"],"pattern":"[0-9]{3}"}]),
                    json!([{"title":"B"}]),
                ),
                (
                    "entities",
                    json!([{"name":"a"},{"name":"b"}]),
                    json!([{"name":"a"},{"name":"b","former_names":["a"]}]),
                ),
                (
                    "entities",
                    json!([{"name":"a","register":{"table":"s.t","column":"id"}}]),
                    json!([{"name":"a","register":{"table":"t","column":"id"}}]),
                ),
                (
                    "entities",
                    json!([{"name":"a","pattern":"[0-9]"}]),
                    json!([{"name":"a","pattern":"[0-9"}]),
                ),
                ("documents", json!(["a.md"]), json!([""])),
                ("image", json!("a.png"), json!("")),
                (
                    "fdl:dbt",
                    json!({"manifest":"target/manifest.json","sql":true}),
                    json!({"manifest":"target/manifest.json","sql":"yes"}),
                ),
            ],
        );
    }

    #[test]
    fn manifest_tables_allow_legacy_file_paths() {
        assert!(check_table_keys(json!({"fdl:unknown":[]}).as_object().unwrap()).is_err());
        assert!(
            check_table_keys(
                json!({"fdl:profile":{},"custom:label":"test"})
                    .as_object()
                    .unwrap()
            )
            .is_ok()
        );
        let mut v = json!({
            "$schema": crate::manifest::MANIFEST_SCHEMA,
            "id": uuid::Uuid::now_v7().to_string(),
            "name": "d",
            "fdl:commit": uuid::Uuid::now_v7().to_string(),
            "created": "2026-01-01T00:00:00Z",
            "resources": [{
                "name": "main.t",
                "type": "table",
                "format": "parquet",
                "schema": {"fields": [{"name": "id", "type": "integer"}]}
            }]
        });
        assert!(
            check("manifest", &v).is_empty(),
            "{:?}",
            check("manifest", &v)
        );
        for key in ["type", "schema"] {
            let mut missing = v.clone();
            missing["resources"][0].as_object_mut().unwrap().remove(key);
            assert!(!check("manifest", &missing).is_empty(), "{key}");
        }
        v["resources"][0]["path"] = json!(["tables/main/t/1.parquet"]);
        v["resources"][0]["fdl:files"] =
            json!([{"path":"tables/main/t/1.parquet","bytes":12,"rows":1}]);
        assert!(check("manifest", &v).is_empty());
        v["resources"][0]["fdl:files"][0]["rows"] = json!(-1);
        assert!(!check("manifest", &v).is_empty());
    }

    #[test]
    fn schema_and_table_vocabulary() {
        cases(
            "schema",
            json!({"schema":"s"}),
            &[
                (
                    "$schema",
                    json!("https://fdl.queria.io/schemas/v2/schema.json"),
                    json!("wrong"),
                ),
                ("hidden", json!(true), json!(0)),
                ("description", json!({"fr":"A"}), json!({"fr":false})),
            ],
        );
        cases(
            "table",
            json!({"table":"s.t"}),
            &[
                (
                    "$schema",
                    json!("https://fdl.queria.io/schemas/v2/table.json"),
                    json!("wrong"),
                ),
                ("primary_key", json!(["id", "type"]), json!(["id", "id"])),
                (
                    "columns",
                    json!([{"name":"a","entity":"jp.city"}]),
                    json!([{"name":"a","entity":""}]),
                ),
                (
                    "columns",
                    json!([{"name":"date","dimension":"time"}]),
                    json!([{"name":"date","dimension":"boolean"}]),
                ),
                (
                    "columns",
                    json!([{"name":"a","role":"measure","unit":{"en":"people"},"aggregate":"none"}]),
                    json!([{"name":"a","role":"metric"}]),
                ),
                (
                    "columns",
                    json!([{"name":"a","role":"entity","entity":"jp.city","form":"name"}]),
                    json!([{"name":"a","role":"entity","entity":"jp.city","form":"code"}]),
                ),
                (
                    "columns",
                    json!([{"name":"date","granularity":"year"}]),
                    json!([{"name":"date","granularity":"annual"}]),
                ),
                (
                    "columns",
                    json!([{"name":"a","description":"x"}]),
                    json!([{"name":"a","title_reading":"x"}]),
                ),
                (
                    "relations",
                    json!([{"subject":"a","property":"p","object":"b"}]),
                    json!([]),
                ),
                (
                    "relations",
                    json!([{"subject":"a","property":"p","object":"b"}]),
                    json!([{"subject":"a","property":"p","object":"b","note":"x"}]),
                ),
                (
                    "relations",
                    json!([{"subject":"a","property":"p","object":"b"}]),
                    json!([{"subject":"a","object":"b"}]),
                ),
                (
                    "metrics",
                    json!([{"name":"n","agg":"count"}]),
                    json!([{"name":"n","agg":"avg"}]),
                ),
                (
                    "metrics",
                    json!([{"name":"n","description":"size"}]),
                    json!([{"name":"n","description":{"en":"size"}}]),
                ),
            ],
        );
        for bad in [
            json!({"table":"t"}),
            json!({"table":"s.t","schema":"s"}),
            json!({"name":"s.t"}),
        ] {
            assert!(!check("table", &bad).is_empty());
        }
        for key in [
            "title_reading",
            "issued",
            "distributions",
            "sql",
            "depends_on",
        ] {
            for (kind, mut record) in [
                ("dataset", json!({"name":"sample"})),
                ("schema", json!({"schema":"s"})),
                ("table", json!({"table":"s.t"})),
            ] {
                record[key] = json!("unused");
                assert!(!check(kind, &record).is_empty(), "{record}");
            }
        }
    }

    #[test]
    fn preserves_language_maps_and_metric_text() {
        let mut record = json!({"title":"a","topics":["b"],"synonyms":[],"columns":[{"name":"n","title":{"en":"x"},"description":"d"}],"metrics":[{"name":"m","description":"d"}]});
        normalize("table", &mut record, "ja");
        assert_eq!(
            record,
            json!({"title":{"ja":"a"},"keywords":{"ja":["b"]},"columns":[{"name":"n","title":{"en":"x"},"description":{"ja":"d"}}],"metrics":[{"name":"m","description":"d"}]})
        );
    }

    #[test]
    fn reports_paths_without_printing_the_dataset() {
        let errors = check(
            "dataset",
            &json!({"issued":"2020","resources":[{"name":"sample"}]}),
        );
        assert_eq!(errors.len(), 2);
        assert!(errors.iter().any(|e| e.starts_with("/issued:")));
        assert!(errors.iter().any(|e| e.starts_with("/name:")));
        assert!(!errors.join(" ").contains("sample"));
    }

    #[test]
    fn diagnostics_keep_warnings_nonfatal() {
        let record = json!({"table":"s.t","metrics":[{"name":"metric"}],"columns":[{"name":"a","entity":"custom"},{"name":"b","entity":"jp.prefecture"}],"primary_key":["id"]});
        let (mut errors, mut warnings) = (vec![], vec![]);
        validate("table", &record, &mut errors, &mut warnings);
        assert!(errors.is_empty());
        assert_eq!(warnings.len(), 1);
        assert_eq!(
            check(
                "dataset",
                &json!({"name":"s","language":"!","image":"","topics":true})
            )
            .len(),
            3
        );
    }

    #[test]
    fn columns_have_one_role() {
        let role = |column: Value| {
            let mut table = json!({"columns":[column]});
            let errors = roles(&mut table);
            assert!(table["columns"][0].get("dimension").is_none());
            (table["columns"][0]["role"].clone(), errors)
        };
        for (column, expected) in [
            (json!({"name":"a"}), Value::Null),
            (json!({"name":"a","entity":"x"}), json!("entity")),
            (
                json!({"name":"a","dimension":"categorical"}),
                json!("category"),
            ),
            (
                json!({"name":"a","dimension":"time","granularity":"year"}),
                json!("time"),
            ),
            (json!({"name":"a","unit":"JPY"}), json!("measure")),
            (json!({"name":"a","role":"category"}), json!("category")),
            (
                json!({"name":"a","role":"time","dimension":"time"}),
                json!("time"),
            ),
            (
                json!({"name":"a","entity":"x","dimension":"categorical"}),
                json!("entity"),
            ),
        ] {
            assert_eq!(role(column), (expected, vec![]));
        }
        for (column, at) in [
            (
                json!({"name":"a","role":"category","entity":"x"}),
                "/columns/0/entity:",
            ),
            (
                json!({"name":"a","role":"measure","dimension":"categorical"}),
                "/columns/0/dimension:",
            ),
            (
                json!({"name":"a","role":"category","granularity":"year"}),
                "/columns/0/granularity:",
            ),
            (
                json!({"name":"a","entity":"x","aggregate":"sum"}),
                "/columns/0/aggregate:",
            ),
            (
                json!({"name":"a","entity":"x","dimension":"time"}),
                "/columns/0/dimension:",
            ),
            (json!({"name":"a","role":"entity"}), "/columns/0/entity:"),
        ] {
            let errors = role(column).1;
            assert_eq!(errors.len(), 1, "{errors:?}");
            assert!(errors[0].starts_with(at), "{errors:?}");
        }
    }

    #[test]
    fn a_register_alone_does_not_describe_an_entity() {
        let register = json!({"table":"s.t","column":"id"});
        assert!(describes(&json!({"name":"a"})));
        assert!(describes(
            &json!({"name":"a","title":"A","register":register})
        ));
        assert!(!describes(&json!({"name":"a","register":register})));
    }

    #[test]
    fn expands_ids_and_warns_on_known_license_override() {
        let mut root =
            json!({"sources":["x"],"licenses":["custom",{"id":"CC0-1.0","title":"mine"}]});
        let mut table = json!({"sources":[{"id":"x","title":"title"}],"licenses":[{"id":"custom","url":"url"},"other"]});
        let (mut errors, mut warnings) = (vec![], vec![]);
        resolve(
            &mut [("root", &mut root), ("table", &mut table)],
            &mut errors,
            &mut warnings,
        );
        assert!(errors.is_empty());
        assert_eq!(warnings.len(), 1);
        assert_eq!(root["sources"], table["sources"]);
        assert_eq!(root["licenses"][0], table["licenses"][0]);
        assert_eq!(table["licenses"][1], json!({"id":"other"}));
        assert_eq!(root["licenses"][1]["title"], "CC0 1.0 Universal");
    }

    #[test]
    fn conflicts_and_unresolved_ids() {
        let mut root = json!({"sources":["missing",{"id":"x","title":"a"}],"licenses":[{"id":"custom","title":"a"}]});
        let mut table =
            json!({"sources":[{"id":"x","title":"b"}],"licenses":[{"id":"custom","title":"b"}]});
        let mut errors = vec![];
        resolve(
            &mut [("root", &mut root), ("table", &mut table)],
            &mut errors,
            &mut vec![],
        );
        assert_eq!(errors.len(), 3);
        assert!(errors.iter().any(|e| e.contains("missing")));
        assert_eq!(
            errors
                .iter()
                .filter(|e| e.contains("root") && e.contains("table"))
                .count(),
            2
        );
    }
}
