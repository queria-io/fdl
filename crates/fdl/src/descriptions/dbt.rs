//! Translate enabled dbt models into table descriptions. The regular description
//! checks handle vocabulary and matching against the tables in this commit.
use super::array;
use crate::keys::{FOREIGN, UNIQUE};
use serde_json::{Value, json};
use std::collections::BTreeMap;

const TABLE_META: &[&str] = &[
    "title",
    "topics",
    "synonyms",
    "hidden",
    "primary_key",
    "unique_keys",
    "foreign_keys",
    "relations",
    "licenses",
    "sources",
    "temporal_coverage",
    "spatial_coverage",
    "documents",
    "annotations",
];
const COLUMN_META: &[&str] = &["title", "topics", "synonyms", "asset", "annotations"];

/// Leave unrelated dbt metadata in the manifest. Older manifests expose
/// metadata directly on a node rather than under its config.
fn properties(node: &Value, keys: &[&str], at: &str, errors: &mut Vec<String>) -> Value {
    let mut out = json!({});
    let description = &node["description"];
    if !description.is_null() && description != "" {
        if description.is_string() {
            out["description"] = description.clone();
        } else {
            errors.push(format!("{at}.description: expected a string"));
        }
    }
    let (field, meta) = if node["config"]["meta"]
        .as_object()
        .is_some_and(|m| !m.is_empty())
    {
        ("config.meta", &node["config"]["meta"])
    } else {
        ("meta", &node["meta"])
    };
    for &key in keys {
        if let Some(value) = meta.get(key) {
            out[key] = value.clone();
        }
    }
    for key in [
        "title_reading",
        "issued",
        "distributions",
        "sql",
        "depends_on",
    ] {
        if meta.get(key).is_some() {
            errors.push(format!("{at}.{field}.{key}: unsupported property"));
        }
    }
    out
}

fn metrics(manifest: &Value) -> BTreeMap<&str, Vec<Value>> {
    let mut models = BTreeMap::new();
    for model in manifest["semantic_models"]
        .as_object()
        .into_iter()
        .flat_map(|m| m.values())
    {
        if let (Some(name), Some(nodes)) = (
            model["name"].as_str(),
            model["depends_on"]["nodes"].as_array(),
        ) {
            models.insert(name, nodes);
        }
    }
    let mut result = BTreeMap::<&str, Vec<Value>>::new();
    for metric in manifest["metrics"]
        .as_object()
        .into_iter()
        .flat_map(|m| m.values())
    {
        if metric["type"] != "simple" {
            continue;
        }
        let params = &metric["type_params"];
        let aggregation = &params["metric_aggregation_params"];
        let Some(nodes) = aggregation["semantic_model"]
            .as_str()
            .and_then(|name| models.get(name))
        else {
            continue;
        };
        let mut entry = json!({"name": metric["name"]});
        for (key, value) in [
            ("agg", &aggregation["agg"]),
            ("expr", &params["expr"]),
            ("description", &metric["description"]),
        ] {
            if !value.is_null() && value != "" {
                entry[key] = value.clone();
            }
        }
        for uid in nodes.iter().filter_map(Value::as_str) {
            result.entry(uid).or_default().push(entry.clone());
        }
    }
    result
}

/// Collect both model and column constraints, keeping locations for conflicts.
fn keys(node: &Value, kind: &str, at: &str, column: Option<&Value>) -> Vec<(String, Value)> {
    let mut found = Vec::new();
    for (i, constraint) in node["constraints"]
        .as_array()
        .into_iter()
        .flatten()
        .enumerate()
    {
        if constraint["type"] == kind {
            let names = match column {
                Some(name) => json!([name]),
                None => constraint["columns"].clone(),
            };
            found.push((format!("{at}.constraints[{i}]"), names));
        }
    }
    found
}

/// A key that a constraint or a test of dbt states.
#[derive(Clone)]
pub struct Candidate {
    pub table: String,
    pub kind: &'static str,
    pub key: Value,
    /// Where dbt states it.
    pub at: String,
    pub note: Option<String>,
}

#[derive(Default)]
pub struct Stated {
    pub tables: Vec<(String, Value)>,
    pub candidates: Vec<Candidate>,
    /// Constraints and tests that are not a key of FDL, and why.
    pub skipped: Vec<String>,
}

impl Stated {
    pub fn skipped_constraints(&self) -> impl Iterator<Item = String> {
        let skipped = self.skipped.iter().filter(|s| s.contains(".constraints["));
        skipped.map(|s| format!("{s}, so it is not imported"))
    }
}

/// The package, the name and the version in `ref('package', 'name', v=1)`.
fn arguments(call: &str) -> Option<(Option<&str>, &str, Option<&str>)> {
    let inner = call.trim().strip_prefix("ref(")?.strip_suffix(')')?;
    let (mut names, mut version) = (vec![], None);
    for argument in inner.split(',').map(str::trim) {
        if let Some((key, value)) = argument.split_once('=') {
            if !matches!(key.trim(), "v" | "version") {
                return None;
            }
            version = Some(value.trim().trim_matches(['\'', '"']));
            continue;
        }
        let quoted = ['\'', '"']
            .iter()
            .find_map(|q| argument.strip_prefix(*q)?.strip_suffix(*q));
        names.push(quoted.filter(|s| !s.contains(['\'', '"']))?);
    }
    match names[..] {
        [name] => Some((None, name, version)),
        [package, name] => Some((Some(package), name, version)),
        _ => None,
    }
}

/// The table of the model that `to` names. dbt writes the relation once it has
/// compiled the model, and `ref(...)` as given before that.
fn target(nodes: &Value, node: &Value, to: &str) -> Result<String, String> {
    let models = nodes.as_object().into_iter().flatten();
    let models = models.filter(|(_, n)| n["resource_type"] == "model");
    let mut found: Vec<_> = if to.trim().starts_with("ref(") {
        let (package, name, version) =
            arguments(to).ok_or_else(|| format!("{to} is not a plain ref"))?;
        let text = |v: &Value| v.as_str().map_or_else(|| v.to_string(), str::to_owned);
        models
            .filter(|(_, n)| {
                n["name"] == name
                    && package.is_none_or(|p| n["package_name"] == p)
                    && version.is_none_or(|v| text(&n["version"]) == v)
            })
            .collect()
    } else {
        models.filter(|(_, n)| n["relation_name"] == to).collect()
    };
    if found.len() > 1 {
        let used = node["depends_on"]["nodes"].as_array();
        let used = used.map_or(&[][..], Vec::as_slice);
        found.retain(|(id, _)| used.iter().any(|n| n == id.as_str()));
    }
    match found[..] {
        [(_, model)] => Ok(table_name(model)),
        [] => Err(format!("{to} is not a model")),
        _ => Err(format!("{to} can be several models")),
    }
}

/// The unique and foreign keys in the constraints of a model or a column.
fn constraints(
    nodes: &Value,
    model: &Value,
    node: &Value,
    at: &str,
    column: Option<&Value>,
    stated: &mut Stated,
) {
    let table = table_name(model);
    for (at, columns) in keys(node, "unique", at, column) {
        if columns.as_array().is_some_and(|c| !c.is_empty()) {
            stated.candidates.push(Candidate {
                table: table.clone(),
                kind: UNIQUE,
                key: columns,
                at,
                note: None,
            });
        } else {
            stated
                .skipped
                .push(format!("{at}: the constraint names no columns"));
        }
    }
    for (i, constraint) in array(&node["constraints"]).iter().enumerate() {
        if constraint["type"] != "foreign_key" {
            continue;
        }
        let at = format!("{at}.constraints[{i}]");
        let own = column.map_or_else(|| constraint["columns"].clone(), |name| json!([name]));
        let other = &constraint["to_columns"];
        let to = match constraint["to"].as_str() {
            Some(to) if !array(&own).is_empty() && !array(other).is_empty() => {
                target(nodes, model, to)
            }
            _ => Err("the constraint has no `to` with `to_columns`".into()),
        };
        match to {
            Ok(to) => stated.candidates.push(Candidate {
                table: table.clone(),
                kind: FOREIGN,
                key: json!({ "fields": own, "reference": { "resource": to, "fields": other } }),
                at,
                note: None,
            }),
            Err(e) => stated.skipped.push(format!("{at}: {e}")),
        }
    }
}

/// A key from the `unique` and `relationships` tests that dbt has built in. They
/// say what the author tests, not what the dataset promises.
fn tested(nodes: &Value, id: &str, test: &Value, stated: &mut Stated) {
    let metadata = &test["test_metadata"];
    let name = metadata["name"].as_str().unwrap_or_default();
    if !matches!(name, "unique" | "relationships")
        || !(metadata["namespace"].is_null() || metadata["namespace"] == "dbt")
    {
        return;
    }
    let Some(model) = test["attached_node"].as_str().and_then(|m| nodes.get(m)) else {
        return;
    };
    if model["resource_type"] != "model" {
        return;
    }
    let config = &test["config"];
    let differs = |key: &str, usual: &str| {
        let value = &config[key];
        let same = value
            .as_str()
            .is_some_and(|v| v.eq_ignore_ascii_case(usual));
        !value.is_null() && !same
    };
    let conditional = !config["where"].is_null()
        || !config["limit"].is_null()
        || differs("severity", "error")
        || differs("error_if", "!= 0")
        || differs("fail_calc", "count(*)");
    let kwargs = &metadata["kwargs"];
    let at = format!("{name} test {}", test["name"].as_str().unwrap_or(id));
    let result = (|| {
        if conditional {
            return Err("the test covers only some rows or allows failures".to_owned());
        }
        let column = kwargs["column_name"]
            .as_str()
            .ok_or("the test names no column")?;
        let table = table_name(model);
        if name == "unique" {
            return Ok((UNIQUE, json!([column]), table));
        }
        let (Some(to), Some(field)) = (kwargs["to"].as_str(), kwargs["field"].as_str()) else {
            return Err("the test names no column of another table".to_owned());
        };
        let to = target(nodes, test, to)?;
        let key = json!({ "fields": [column], "reference": { "resource": to, "fields": [field] } });
        Ok((FOREIGN, key, table))
    })();
    match result {
        Ok((kind, key, table)) => stated.candidates.push(Candidate {
            table,
            kind,
            key,
            at,
            note: None,
        }),
        Err(e) => stated.skipped.push(format!("{at}: {e}")),
    }
}

fn table_name(node: &Value) -> String {
    let schema = node["schema"].as_str().unwrap_or_default();
    let alias = node["alias"]
        .as_str()
        .filter(|s| !s.is_empty())
        .or_else(|| node["name"].as_str())
        .unwrap_or_default();
    format!("{schema}.{alias}")
}

fn model(node: &Value, at: &str, errors: &mut Vec<String>) -> Value {
    let mut table = properties(node, TABLE_META, at, errors);
    table["table"] = json!(table_name(node));
    table["materialized"] = node["config"]["materialized"].clone();
    if let Some(path) = node["original_file_path"]
        .as_str()
        .filter(|s| !s.is_empty())
    {
        table["source_path"] = json!(path);
    }
    let mut primary = keys(node, "primary_key", at, None);
    if let Some(pk) = table.get("primary_key") {
        let field = if node["config"]["meta"].get("primary_key").is_some() {
            "config.meta"
        } else {
            "meta"
        };
        primary.push((format!("{at}.{field}.primary_key"), pk.clone()));
    }
    let mut columns = Vec::new();
    if let Some(fields) = node["columns"].as_object() {
        for (key, field) in fields {
            let location = format!("{at}.columns.{key}");
            let mut col = properties(field, COLUMN_META, &location, errors);
            col["name"] = field["name"].clone();
            let name = Some(&col["name"]);
            primary.extend(keys(field, "primary_key", &location, name));
            let dim = &field["dimension"];
            let dim = if dim.is_object() { &dim["type"] } else { dim };
            for (name, value) in [
                ("dimension", dim),
                ("entity", &field["entity"]["name"]),
                ("granularity", &field["granularity"]),
            ] {
                if !value.is_null() && value != "" {
                    col[name] = value.clone();
                }
            }
            columns.push(col);
        }
    } else if !node["columns"].is_null() {
        errors.push(format!("{at}.columns: expected an object"));
    }
    if !columns.is_empty() {
        table["columns"] = Value::Array(columns);
    }
    if primary.len() > 1 {
        let locations = primary.iter().map(|(p, _)| p.as_str()).collect::<Vec<_>>();
        errors.push(format!(
            "primary_key described more than once: {}",
            locations.join(", ")
        ));
    }
    if let Some((_, names)) = primary.into_iter().next() {
        table["primary_key"] = names;
    }
    table
}

/// With `import`, the constraints are declarations of the tables.
pub fn extract(manifest: &Value, import: bool, errors: &mut Vec<String>) -> Stated {
    let mut stated = Stated::default();
    let nodes = &manifest["nodes"];
    let Some(list) = nodes.as_object() else {
        errors.push("nodes: expected an object of dbt nodes".into());
        return stated;
    };
    let mut metrics = metrics(manifest);
    for (uid, node) in list {
        if node["config"]["enabled"] == false {
            continue;
        }
        if node["resource_type"] == "test" {
            tested(nodes, uid, node, &mut stated);
        }
        if node["resource_type"] != "model"
            || !matches!(
                node["config"]["materialized"].as_str(),
                Some("view" | "table" | "incremental")
            )
        {
            continue;
        }
        let at = format!("nodes.{uid}");
        let mut table = model(node, &at, errors);
        if let Some(entries) = metrics.remove(uid.as_str()) {
            table["metrics"] = Value::Array(entries);
        }
        let before = stated.candidates.len();
        constraints(nodes, node, node, &at, None, &mut stated);
        for (key, field) in node["columns"].as_object().into_iter().flatten() {
            let at = format!("{at}.columns.{key}");
            constraints(nodes, node, field, &at, Some(&field["name"]), &mut stated);
        }
        if import {
            for found in stated.candidates.drain(before..) {
                let list = table.as_object_mut().unwrap().entry(found.kind);
                if let Some(list) = list.or_insert_with(|| json!([])).as_array_mut() {
                    list.push(found.key);
                }
            }
        }
        stated.tables.push((at, table));
    }
    stated.tables.sort_by(|a, b| a.0.cmp(&b.0));
    stated
}

/// dbt parses every YAML file under a model path unless explicitly excluded.
pub fn check_ignore(root: &std::path::Path, files: &[std::path::PathBuf]) -> anyhow::Result<()> {
    let project = root.join("dbt_project.yml");
    if !project.is_file() {
        return Ok(());
    }
    let config: serde_yaml::Value = serde_yaml::from_str(&std::fs::read_to_string(project)?)?;
    let mut dirs: Vec<_> = config["model-paths"]
        .as_sequence()
        .into_iter()
        .flatten()
        .filter_map(|v| v.as_str())
        .map(|p| root.join(p))
        .collect();
    if dirs.is_empty() {
        dirs.push(root.join("models"));
    }
    // dbt follows links, and a file goes by only one of the paths to it.
    let real = |path: &std::path::Path| path.canonicalize().unwrap_or_else(|_| path.to_owned());
    let inside = |file: &std::path::Path| {
        let target = real(file);
        { dirs.iter() }.any(|dir| file.starts_with(dir) || target.starts_with(real(dir)))
    };
    if files
        .iter()
        .any(|p| p.extension().is_some_and(|e| e == "yml") && inside(&root.join(p)))
    {
        let ignored = std::fs::read_to_string(root.join(".dbtignore")).unwrap_or_default();
        anyhow::ensure!(
            ignored.lines().any(|line| matches!(
                line.trim().trim_start_matches('/'),
                "*.fdl.yml" | "**/*.fdl.yml"
            )),
            "add *.fdl.yml to .dbtignore for descriptions under model paths"
        );
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn model_node() -> Value {
        json!({"resource_type":"model","schema":"main","name":"orders", "alias":"sales",
            "original_file_path":"models/orders.sql", "compiled_code":"SELECT 1",
            "config":{"materialized":"table","meta":{"title":{"en":"Sales"},"other":true}},
            "description":"Orders by item",
            "columns":{"id":{"name":"id","description":"","config":{"meta":{"title":"ID","asset":false}},
                "entity":{"name":"jp.city"},"constraints":[{"type":"primary_key"}]},
                "month":{"name":"month","dimension":{"type":"time"},"granularity":"month"},
                "kind":{"name":"kind","dimension":"categorical","description":"Item type"}}})
    }

    #[test]
    fn reads_model_column_and_constraint_properties() {
        let mut errors = vec![];
        let manifest = json!({"nodes":{"model.shop.orders":model_node()}});
        let result = extract(&manifest, false, &mut errors).tables;
        assert!(errors.is_empty());
        assert_eq!(result[0].0, "nodes.model.shop.orders");
        assert_eq!(
            result[0].1,
            json!({"table":"main.sales","materialized":"table","source_path":"models/orders.sql",
            "title":{"en":"Sales"},"description":"Orders by item","primary_key":["id"],
            "columns":[{"name":"id","title":"ID","asset":false,"entity":"jp.city"},
                {"name":"month","dimension":"time","granularity":"month"},
                {"name":"kind","dimension":"categorical","description":"Item type"}]})
        );
    }

    #[test]
    fn matches_simple_metrics_by_semantic_model_and_node_id() {
        let mut errors = vec![];
        let manifest = json!({
            "nodes":{"model.shop.orders":model_node()},
            "semantic_models":{"semantic_model.shop.sales":{"name":"sales","depends_on":{"nodes":["model.shop.orders"]}}},
            "metrics":{"gross":{"name":"gross","description":"Gross sales","type":"simple",
                "type_params":{"expr":"quantity * price","metric_aggregation_params":{"semantic_model":"sales","agg":"sum"}}},
                "ratio":{"type":"ratio","type_params":{"metric_aggregation_params":{"semantic_model":"sales"}}},
                "other":{"type":"simple","type_params":{"metric_aggregation_params":{"semantic_model":"other"}}}}});
        let result = extract(&manifest, false, &mut errors).tables;
        assert!(errors.is_empty());
        assert_eq!(
            result[0].1["metrics"],
            json!([{"name":"gross","description":"Gross sales","agg":"sum","expr":"quantity * price"}])
        );
    }

    #[test]
    fn supports_composite_keys_and_reports_every_duplicate() {
        let mut node = model_node();
        node["columns"]["id"]["constraints"] = json!([]);
        node["constraints"] = json!([{"type":"primary_key","columns":["id","month"]}]);
        let mut errors = vec![];
        let value = model(&node, "nodes.m", &mut errors);
        assert_eq!(value["primary_key"], json!(["id", "month"]));
        assert!(errors.is_empty());
        node["columns"]["id"]["constraints"] = json!([{"type":"primary_key"}]);
        node["config"]["meta"]["primary_key"] = json!(["id"]);
        model(&node, "nodes.m", &mut errors);
        for path in [
            "nodes.m.columns.id.constraints[0]",
            "nodes.m.constraints[0]",
            "nodes.m.config.meta.primary_key",
        ] {
            assert!(errors[0].contains(path));
        }
    }

    #[test]
    fn skips_disabled_ephemeral_and_non_model_nodes() {
        let mut manifest = json!({"nodes":{}});
        for (i, kind) in ["view", "incremental", "ephemeral", "table", "table"]
            .iter()
            .enumerate()
        {
            let mut node = model_node();
            node["config"]["materialized"] = json!(kind);
            node["config"]["enabled"] = json!(i != 3);
            if i == 4 {
                node["resource_type"] = json!("seed");
            }
            manifest["nodes"][i.to_string()] = node;
        }
        let found = extract(&manifest, false, &mut vec![]).tables;
        assert_eq!(found.len(), 2);
        assert_eq!(found[0].1["materialized"], "view");
        assert_eq!(found[1].1["materialized"], "incremental");
    }

    #[test]
    fn rejects_removed_meta_keys_and_invalid_native_descriptions() {
        let mut node = model_node();
        node["description"] = json!({"en":"Sales"});
        node["columns"]["id"]["config"]["meta"]["title_reading"] = json!("ID");
        node["config"]["meta"]["issued"] = json!("2000-01-01");
        let mut errors = vec![];
        model(&node, "nodes.m", &mut errors);
        assert_eq!(errors.len(), 3);
        assert!(
            errors
                .iter()
                .any(|s| s.contains("nodes.m.columns.id.config.meta.title_reading"))
        );
        errors.clear();
        extract(&json!({"nodes":[]}), false, &mut errors);
        assert_eq!(errors.len(), 1);
    }
}
