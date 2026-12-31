//! Only explicit declarations enter the manifest. Test-derived keys and
//! constraints with import disabled are suggestions shown by `fdl check`.
use super::super::{array, constraints::signature};
use super::{enabled_model, name};
use crate::manifest::qualified;
use serde_json::{Map, Value, json};
use std::collections::BTreeMap;

type Result<T> = std::result::Result<T, &'static str>;
const UNIQUE: &str = "unique_keys";
const FOREIGN: &str = "foreign_keys";

pub(super) struct Catalog<'a> {
    nodes: &'a Map<String, Value>,
    tables: BTreeMap<String, &'a Value>,
}

fn property(key: &Value) -> &'static str {
    if key.is_array() { UNIQUE } else { FOREIGN }
}

// Resolve a literal ref without evaluating Jinja. Any other expression must
// match an actual compiled relation in its entirety.
fn literal(s: &str) -> Option<&str> {
    let s = s.trim();
    let quote = s.chars().next()?;
    if !matches!(quote, '\'' | '"') {
        return None;
    }
    let text = s.strip_prefix(quote)?.strip_suffix(quote)?;
    (!text.is_empty() && !text.contains(['\'', '"', '\\'])).then_some(text)
}

fn matches_ref(args: &str, model: &Value) -> bool {
    let mut parts: Vec<_> = args.split(',').map(str::trim).collect();
    if let Some((arg, version)) = parts.last().and_then(|s| s.split_once('=')) {
        let arg_version = version.trim();
        let version = literal(arg_version).unwrap_or(arg_version);
        if !matches!(arg.trim(), "version" | "v")
            || match &model["version"] {
                Value::String(value) => literal(arg_version) != Some(value.as_str()),
                Value::Number(value) => value.to_string() != version,
                _ => true,
            }
        {
            return false;
        }
        parts.pop();
    }
    let Some(model_name) = parts.pop().and_then(literal) else {
        return false;
    };
    model["name"] == model_name
        && match parts.as_slice() {
            [] => true,
            [package] => literal(package).is_some_and(|pkg| model["package_name"] == pkg),
            _ => false,
        }
}

fn columns(resource: &Value, fields: &Value) -> Result<Value> {
    let mut names = Vec::<&str>::new();
    for field in array(fields) {
        let raw = field.as_str().ok_or("expected a column name")?;
        let actual = array(&resource["schema"]["fields"])
            .iter()
            .filter_map(|f| f["name"].as_str())
            .find(|n| n.eq_ignore_ascii_case(raw))
            .ok_or("expression or unknown column")?;
        if names.contains(&actual) {
            return Err("duplicate column");
        }
        names.push(actual);
    }
    if names.is_empty() {
        return Err("missing columns");
    }
    Ok(json!(names))
}

impl<'a> Catalog<'a> {
    pub(super) fn new(nodes: &'a Map<String, Value>, dataset: &'a Value) -> Self {
        let tables = array(&dataset["resources"])
            .iter()
            .filter_map(|r| Some((qualified(r["name"].as_str()?).to_lowercase(), r)))
            .collect();
        Self { nodes, tables }
    }

    fn table(&self, model: &Value) -> Result<&Value> {
        if !enabled_model(model) || model["config"]["materialized"] == "view" {
            return Err("not an enabled physical model");
        }
        self.tables
            .get(&name(model).to_lowercase())
            .copied()
            .ok_or("model is not in the dataset")
    }

    fn target(&self, node: &Value, to: &Value) -> Result<&Value> {
        let to = to
            .as_str()
            .filter(|s| !s.is_empty())
            .ok_or("missing foreign key target")?;
        let args = to.strip_prefix("ref(").and_then(|s| s.strip_suffix(')'));
        let mut matches = array(&node["depends_on"]["nodes"])
            .iter()
            .filter_map(|id| self.nodes.get(id.as_str()?))
            .filter(|m| m["resource_type"] == "model")
            .filter(|m| match args {
                Some(args) => matches_ref(args, m),
                None => m["relation_name"] == to,
            });
        let model = matches
            .next()
            .ok_or("unresolved target (expected a model dependency)")?;
        if matches.next().is_some() {
            return Err("ambiguous target");
        }
        let source = node["attached_node"]
            .as_str()
            .and_then(|id| self.nodes.get(id))
            .unwrap_or(node);
        if let (Some(a), Some(b)) = (source["database"].as_str(), model["database"].as_str())
            && a != b
        {
            return Err("target is in another database");
        }
        self.table(model)
    }

    fn key(
        &self,
        node: &Value,
        model: &Value,
        constraint: &Value,
        column: Option<&Value>,
    ) -> Result<Value> {
        let source = self.table(model)?;
        if !constraint["expression"].is_null() && constraint["expression"] != "" {
            return Err("constraint expression");
        }
        let fields = match column {
            Some(c) => columns(source, &json!([c]))?,
            None => columns(source, &constraint["columns"])?,
        };
        if constraint["type"] == "unique" {
            return Ok(fields);
        }
        let target = self.target(node, &constraint["to"])?;
        let to_fields = columns(target, &constraint["to_columns"])?;
        if array(&fields).len() != array(&to_fields).len() {
            return Err("foreign key column count mismatch");
        }
        let mut reference = json!({"fields": to_fields});
        if target["name"] != source["name"] {
            reference["resource"] = target["name"].clone();
        }
        Ok(json!({"fields": fields, "reference": reference}))
    }

    fn native(&self, node: &Value, at: &str, mut visit: impl FnMut(String, Result<Value>)) {
        let mut collect = |item: &Value, path: &str, column: Option<&Value>| {
            for (i, c) in array(&item["constraints"]).iter().enumerate() {
                if matches!(c["type"].as_str(), Some("unique" | "foreign_key")) {
                    visit(
                        format!("{path}.constraints[{i}]"),
                        self.key(node, node, c, column),
                    );
                }
            }
        };
        collect(node, at, None);
        if let Some(fields) = node["columns"].as_object() {
            for (id, field) in fields {
                collect(field, &format!("{at}.columns.{id}"), Some(&field["name"]));
            }
        }
    }

    pub(super) fn import(
        &self,
        node: &Value,
        at: &str,
        table: &mut Value,
        enabled: bool,
        errors: &mut Vec<String>,
        warnings: &mut Vec<String>,
    ) {
        let source = name(node);
        let mut locations = BTreeMap::new();
        let mut record = |key: &Value, path: String| {
            let id = signature(key, &source).to_lowercase();
            if let Some(first) = locations.insert(id, path.clone()) {
                errors.push(format!("key described more than once: {first}, {path}"));
                return false;
            }
            true
        };
        for prop in [UNIQUE, FOREIGN] {
            let meta = if node["config"]["meta"].get(prop).is_some() {
                "config.meta"
            } else {
                "meta"
            };
            for (i, key) in array(&table[prop]).iter().enumerate() {
                record(key, format!("{at}.{meta}.{prop}[{i}]"));
            }
        }
        if enabled {
            self.native(node, at, |path, result| match result {
                Ok(key) if record(&key, path.clone()) => {
                    let prop = property(&key);
                    let list = table
                        .as_object_mut()
                        .unwrap()
                        .entry(prop)
                        .or_insert_with(|| json!([]));
                    // Malformed metadata is reported by the table schema validator.
                    if let Some(keys) = list.as_array_mut() {
                        keys.push(key);
                    }
                }
                Ok(_) => {}
                Err(reason) => warnings.push(format!("{path}: skipped constraint: {reason}")),
            });
        }
    }
}

fn unique(resource: &Value, fields: &Value) -> bool {
    let id = signature(fields, "");
    let pk = crate::manifest::primary_key(resource)
        .cloned()
        .unwrap_or(Value::Null);
    std::iter::once(&pk)
        .chain(array(&resource["schema"]["uniqueKeys"]))
        .any(|key| key.is_array() && signature(key, "") == id)
}

impl Catalog<'_> {
    fn test(&self, test: &Value) -> Result<(String, Value)> {
        let meta = &test["test_metadata"];
        let config = &test["config"];
        if config["enabled"] == false {
            return Err("disabled test");
        }
        if !meta["namespace"].is_null() && meta["namespace"] != "dbt" {
            return Err("custom test namespace");
        }
        if !config["where"].is_null() || !config["limit"].is_null() {
            return Err("filtered test (where or limit)");
        }
        for (field, default) in [
            ("severity", "ERROR"),
            ("fail_calc", "count(*)"),
            ("error_if", "!= 0"),
            ("warn_if", "!= 0"),
        ] {
            if !config[field].is_null()
                && !config[field]
                    .as_str()
                    .is_some_and(|v| v.eq_ignore_ascii_case(default))
            {
                return Err("nonstandard test severity or failure condition");
            }
        }
        let attached = &test["attached_node"];
        let model = attached
            .as_str()
            .and_then(|uid| self.nodes.get(uid))
            .filter(|_| array(&test["depends_on"]["nodes"]).contains(attached))
            .ok_or("missing attached model dependency")?;
        let args = &meta["kwargs"];
        let column = &test["column_name"];
        if !column.is_string() || column != &args["column_name"] {
            return Err("expression or missing test column");
        }
        let c = if meta["name"] == "unique" {
            json!({"type":"unique"})
        } else {
            json!({"type":"foreign_key","to":args["to"],"to_columns":[args["field"]]})
        };
        Ok((name(model), self.key(test, model, &c, Some(column))?))
    }

    fn suggestion(&self, table: &str, key: Value) -> Option<String> {
        let resource = self.tables.get(&table.to_lowercase())?;
        let mut note = "";
        if key.is_array() {
            if unique(resource, &key) {
                return None;
            }
        } else {
            let id = signature(&key, table);
            if array(&resource["schema"]["foreignKeys"])
                .iter()
                .any(|k| signature(k, table) == id)
            {
                return None;
            }
            let reference = &key["reference"];
            let target = qualified(reference["resource"].as_str().unwrap_or(table));
            if !unique(
                self.tables.get(&target.to_lowercase())?,
                &reference["fields"],
            ) {
                note = "\ttarget needs a primary or unique key";
            }
        }
        let declaration =
            json!({"table": qualified(resource["name"].as_str()?), (property(&key)): [key]});
        Some(format!("{declaration}{note}"))
    }
}

pub(in super::super) fn candidates(
    manifest: &Value,
    import_constraints: bool,
    dataset: &Value,
) -> Vec<String> {
    let Some(nodes) = manifest["nodes"].as_object() else {
        return vec![];
    };
    let catalog = Catalog::new(nodes, dataset);
    let mut lines = Vec::new();
    let mut render = |path: String, result: Result<(String, Value)>| match result {
        Ok((table, key)) => {
            if let Some(s) = catalog.suggestion(&table, key) {
                lines.push(format!("candidate\t{path}\t{s}"));
            }
        }
        Err(reason) => lines.push(format!("skipped\t{path}\t{reason}")),
    };
    for (uid, node) in nodes {
        if !import_constraints && enabled_model(node) {
            catalog.native(node, &format!("nodes.{uid}"), |path, result| {
                render(path, result.map(|key| (name(node), key)));
            });
        } else if node["resource_type"] == "test"
            && matches!(
                node["test_metadata"]["name"].as_str(),
                Some("unique" | "relationships")
            )
        {
            render(format!("nodes.{uid}"), catalog.test(node));
        }
    }
    lines.sort();
    lines
}

#[cfg(test)]
mod tests {
    use super::super::extract;
    use super::*;

    fn fixture() -> (Value, Value) {
        let manifest = json!({"nodes":{
            "model.ex.parent":{"resource_type":"model","package_name":"ex","name":"parent","alias":"companies",
                "schema":"main","relation_name":"\"store\".\"main\".\"companies\"",
                "config":{"materialized":"table"},
                "columns":{"code":{"name":"code","constraints":[{"type":"unique"}]}}},
            "model.ex.child":{"resource_type":"model","name":"child","schema":"main",
                "config":{"materialized":"incremental","unique_key":"ignored"},
                "depends_on":{"nodes":["model.ex.parent"]},
                "constraints":[{"type":"unique","columns":["firm","yr"]},
                    {"type":"foreign_key","columns":["firm","yr"],"to":"ref('parent')","to_columns":["id","year"]}],
                "columns":{"code":{"name":"code","constraints":[{"type":"foreign_key","to":"ref('parent')","to_columns":["code"]}]}}}
        }});
        let dataset = json!({"resources":[
            {"name":"main.child","schema":{"fields":[{"name":"firm"},{"name":"yr"},{"name":"code"}]}},
            {"name":"main.companies","schema":{"fields":[{"name":"id"},{"name":"year"},{"name":"code"}]}}
        ]});
        (manifest, dataset)
    }

    #[test]
    fn native_keys_are_opt_in_and_resolve_parse_and_compile_to_the_same_alias() {
        let (mut manifest, dataset) = fixture();
        let mut errors = vec![];
        let mut warnings = vec![];
        let off = extract(&manifest, &mut errors, &mut warnings, false, &dataset);
        assert!(
            off.iter()
                .all(|(_, v)| v.get(UNIQUE).is_none() && v.get(FOREIGN).is_none())
        );
        assert_eq!(candidates(&manifest, false, &dataset).len(), 4);
        let parsed = extract(&manifest, &mut errors, &mut warnings, true, &dataset);
        assert_eq!(parsed[0].1[UNIQUE], json!([["firm", "yr"]]));
        assert_eq!(
            parsed[0].1[FOREIGN],
            json!([
            {"fields":["firm","yr"],"reference":{"resource":"main.companies","fields":["id","year"]}},
            {"fields":["code"],"reference":{"resource":"main.companies","fields":["code"]}}])
        );
        assert_eq!(parsed[1].1[UNIQUE], json!([["code"]]));
        let relation = manifest["nodes"]["model.ex.parent"]["relation_name"].clone();
        let child = &mut manifest["nodes"]["model.ex.child"];
        child["constraints"][1]["to"] = relation.clone();
        child["columns"]["code"]["constraints"][0]["to"] = relation;
        assert_eq!(
            parsed,
            extract(&manifest, &mut errors, &mut warnings, true, &dataset)
        );
        assert!(errors.is_empty() && warnings.is_empty());
    }

    #[test]
    fn explicit_meta_is_always_read_and_conflicts_point_to_both_inputs() {
        let (mut manifest, dataset) = fixture();
        let child = &mut manifest["nodes"]["model.ex.child"];
        child["config"]["meta"] = json!({"unique_keys":[["yr","firm"]]});
        manifest["nodes"]["model.ex.parent"]["meta"] = json!({"unique_keys":[["year"]]});
        let mut errors = vec![];
        let off = extract(&manifest, &mut errors, &mut vec![], false, &dataset);
        assert_eq!(off[0].1[UNIQUE], json!([["yr", "firm"]]));
        assert_eq!(off[1].1[UNIQUE], json!([["year"]]));
        assert!(errors.is_empty());
        extract(&manifest, &mut errors, &mut vec![], true, &dataset);
        assert_eq!(errors.len(), 1);
        assert!(
            errors[0].contains("config.meta.unique_keys[0]")
                && errors[0].contains("constraints[0]")
        );
    }

    #[test]
    fn unresolved_or_ambiguous_targets_are_not_silently_substituted() {
        let (mut manifest, dataset) = fixture();
        let nodes = &mut manifest["nodes"];
        let mut other = nodes["model.ex.parent"].clone();
        other["package_name"] = json!("another");
        other["alias"] = json!("other");
        other["relation_name"] = json!("\"other\".\"main\".\"companies\"");
        nodes["model.another.parent"] = other;
        nodes["model.ex.parent"]["version"] = json!(2);
        nodes["model.ex.child"]["depends_on"]["nodes"] =
            json!(["model.another.parent", "model.ex.parent"]);
        let catalog = Catalog::new(nodes.as_object().unwrap(), &dataset);
        let resolve = |to: &str| {
            catalog
                .target(&nodes["model.ex.child"], &json!(to))
                .map(|r| r["name"].clone())
        };
        assert_eq!(resolve("ref('parent')"), Err("ambiguous target"));
        assert_eq!(
            resolve("ref('ex', 'parent', version=2)"),
            Ok(json!("main.companies"))
        );
        assert!(resolve("ref('ex', 'parent', v=1)").is_err());
        assert_eq!(
            resolve("ref('another', 'parent')"),
            Err("model is not in the dataset")
        );
        assert!(resolve("source('ex','parent')").is_err());
        assert!(resolve("\"third\".\"main\".\"companies\"").is_err());
        let mut warnings = vec![];
        let tables = extract(&manifest, &mut vec![], &mut warnings, true, &dataset);
        assert_eq!(warnings.len(), 3);
        assert_eq!(
            warnings
                .iter()
                .filter(|w| w.contains("ambiguous target"))
                .count(),
            2
        );
        assert!(
            warnings
                .iter()
                .any(|w| w.contains("model is not in the dataset"))
        );
        assert!(tables.iter().all(|(_, v)| v.get(FOREIGN).is_none()));
    }

    #[test]
    fn bad_pair_counts_and_other_databases_are_not_imported() {
        let (mut manifest, dataset) = fixture();
        let child = &mut manifest["nodes"]["model.ex.child"];
        child["constraints"][1]["to_columns"] = json!(["id"]);
        let mut warnings = vec![];
        extract(&manifest, &mut vec![], &mut warnings, true, &dataset);
        assert_eq!(warnings.len(), 1);
        assert!(warnings[0].contains("count mismatch"));
        manifest["nodes"]["model.ex.child"]["database"] = json!("a");
        manifest["nodes"]["model.ex.parent"]["database"] = json!("b");
        warnings.clear();
        extract(&manifest, &mut vec![], &mut warnings, true, &dataset);
        assert_eq!(warnings.len(), 2);
        assert!(warnings.iter().all(|w| w.contains("another database")));
    }

    #[test]
    fn tests_only_offer_unconditional_undeclared_keys() {
        let (mut manifest, mut dataset) = fixture();
        let nodes = &mut manifest["nodes"];
        let mut test = json!({"resource_type":"test","attached_node":"model.ex.child",
            "depends_on":{"nodes":["model.ex.parent","model.ex.child"]},"column_name":"code",
            "test_metadata":{"name":"relationships","kwargs":{"column_name":"code","field":"code","to":"ref('parent')"}}});
        nodes["test.rel"] = test.clone();
        test["test_metadata"] = json!({"name":"unique","kwargs":{"column_name":"code"}});
        test["depends_on"]["nodes"] = json!(["model.ex.child"]);
        nodes["test.uniq"] = test.clone();
        for (id, config) in [
            ("where", json!({"where":"condition"})),
            ("warn", json!({"severity":"WARN"})),
            ("disabled", json!({"enabled":false})),
            ("limit", json!({"limit":5})),
            ("custom", json!({"error_if":"> 2"})),
        ] {
            test["config"] = config;
            nodes[format!("test.{id}")] = test.clone();
        }
        test["config"] = json!({});
        test["column_name"] = Value::Null;
        nodes["test.expression"] = test;
        let lines = candidates(&manifest, true, &dataset);
        assert_eq!(lines.iter().filter(|l| l.starts_with("skipped")).count(), 6);
        assert_eq!(lines.len(), 8);
        assert!(lines[0].contains("target needs") && lines[0].contains("main.companies"));
        assert!(lines[1].contains("unique_keys"));
        dataset["resources"][0]["schema"]["primaryKey"] = json!(["code"]);
        dataset["resources"][1]["schema"]["uniqueKeys"] = json!([["code"]]);
        let lines = candidates(&manifest, true, &dataset);
        assert_eq!(lines.len(), 7);
        assert!(!lines[0].contains("target needs"));
        dataset["resources"][0]["schema"]["foreignKeys"] = json!([
            {"fields":["code"],"reference":{"fields":["code"],"resource":"main.companies"}}]);
        assert!(
            candidates(&manifest, true, &dataset)
                .iter()
                .all(|l| l.starts_with("skipped"))
        );
    }
}
