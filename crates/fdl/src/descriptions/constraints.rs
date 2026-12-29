//! Resolve keys after collecting the descriptions of all tables.
use super::{Records, Report, array};
use crate::manifest::qualified;
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

pub(super) const KEYS: [(&str, &str); 2] = [
    ("unique_keys", "uniqueKeys"),
    ("foreign_keys", "foreignKeys"),
];

pub(super) fn inline(resource: &Value, desc: &mut Value, at: &str, report: &mut Report) {
    for (key, standard) in KEYS {
        let Some(mut list) = resource["schema"].get(standard).cloned() else {
            continue;
        };
        if desc.get(key).is_some() {
            report
                .errors
                .push(format!("{at}: both {key} and schema/{standard} supplied"));
        }
        if standard == "foreignKeys" {
            for fk in list.as_array_mut().into_iter().flatten() {
                for path in ["/fields", "/reference/fields"] {
                    if let Some(fields) = fk.pointer_mut(path)
                        && fields.is_string()
                    {
                        *fields = json!([fields.take()]);
                    }
                }
                if let Some(r) = fk.get_mut("reference").and_then(Value::as_object_mut)
                    && r.get("resource").and_then(Value::as_str) == Some("")
                {
                    r.remove("resource");
                }
            }
        }
        desc[key] = list;
    }
}

pub(super) fn normalize(record: &mut Value, name: &str, spelling: &BTreeMap<String, String>) {
    let correct = |columns: &mut Value, table: &str| {
        for c in columns.as_array_mut().into_iter().flatten() {
            if let Some(actual) = c
                .as_str()
                .and_then(|c| spelling.get(&format!("{table}.{c}").to_lowercase()))
            {
                *c = json!(actual);
            }
        }
    };
    for key in record
        .get_mut("unique_keys")
        .and_then(Value::as_array_mut)
        .into_iter()
        .flatten()
    {
        correct(key, name);
    }
    for fk in record
        .get_mut("foreign_keys")
        .and_then(Value::as_array_mut)
        .into_iter()
        .flatten()
    {
        if let Some(fields) = fk.get_mut("fields") {
            correct(fields, name);
        }
        let Some(r) = fk.get_mut("reference").and_then(Value::as_object_mut) else {
            continue;
        };
        let mut target = name.to_owned();
        if let Some(raw) = r.get("resource").and_then(Value::as_str)
            && !raw.is_empty()
        {
            target = qualified(raw).to_lowercase();
            if target == name {
                r.remove("resource");
            } else {
                r.insert("resource".into(), json!(target));
            }
        }
        if let Some(fields) = r.get_mut("fields") {
            correct(fields, &target);
        }
    }
}

fn names(v: &Value) -> BTreeSet<&str> {
    array(v).iter().filter_map(Value::as_str).collect()
}

// Order does not matter for uniqueness, but each foreign key pair is positional.
pub(super) fn signature(key: &Value, table: &str) -> String {
    if key.is_array() {
        return json!(names(key)).to_string();
    }
    let r = &key["reference"];
    let target = qualified(r["resource"].as_str().unwrap_or(table));
    let pairs: BTreeMap<_, _> = array(&key["fields"])
        .iter()
        .zip(array(&r["fields"]))
        .filter_map(|(a, b)| Some((a.as_str()?, b.as_str()?)))
        .collect();
    json!([target, pairs]).to_string()
}

pub(super) fn apply(dataset: &mut Value, tables: &mut Records) -> Result<()> {
    let Some(resources) = dataset.get_mut("resources").and_then(Value::as_array_mut) else {
        return Ok(());
    };
    for r in resources.iter_mut() {
        let qname = qualified(r["name"].as_str().unwrap());
        r["name"] = json!(qname);
        let table = tables.get_mut(&qname).unwrap().as_object_mut().unwrap();
        if let Some(pk) = table.remove("primary_key") {
            r["schema"]["primaryKey"] = pk;
        }
        r.as_object_mut().unwrap().shift_remove("primary_key");
        for (key, standard) in KEYS {
            if let Some(mut list) = table.remove(key) {
                if key == "foreign_keys" {
                    for fk in list.as_array_mut().unwrap() {
                        if let Some(target) = fk["reference"]["resource"].as_str() {
                            let target = qualified(target);
                            if target == qname {
                                fk["reference"].as_object_mut().unwrap().remove("resource");
                            } else {
                                fk["reference"]["resource"] = json!(target);
                            }
                        }
                    }
                }
                r["schema"][standard] = list;
            }
        }
        for col in table.get("columns").into_iter().flat_map(array) {
            if let Some(entity) = col.get("entity")
                && let Some(f) = r["schema"]["fields"]
                    .as_array_mut()
                    .unwrap()
                    .iter_mut()
                    .find(|f| f["name"] == col["name"])
            {
                f["entity"] = entity.clone();
            }
        }
    }
    validate_keys(resources)
}

fn column<'a>(r: &'a Value, key: &Value) -> Result<(&'a str, &'a Value)> {
    let name = &r["name"];
    let col = array(&r["schema"]["fields"])
        .iter()
        .find(|c| c["name"] == *key)
        .with_context(|| format!("{name}: unknown key column {key}"))?;
    let kind = col
        .get("fdl:type")
        .unwrap_or(&col["type"])
        .as_str()
        .unwrap_or("");
    ensure!(
        matches!(
            kind,
            "int"
                | "long"
                | "integer"
                | "boolean"
                | "string"
                | "uuid"
                | "date"
                | "time"
                | "datetime"
                | "timestamp"
                | "timestamptz"
        ) || kind.starts_with("decimal("),
        "{name}.{key}: unsupported key type {kind}"
    );
    // The width of an integer does not matter to a comparison.
    let kind = if matches!(kind, "int" | "long") {
        "integer"
    } else {
        kind
    };
    let entity = col.get(crate::manifest::ENTITY).unwrap_or(&col["entity"]);
    Ok((kind, entity))
}

fn indexed(resources: &[Value]) -> BTreeMap<&str, &Value> {
    { resources.iter() }
        .filter(|r| r.get("schema").is_some())
        .filter_map(|r| Some((r["name"].as_str()?, r)))
        .collect()
}

fn foreign_key(indexed: &BTreeMap<&str, &Value>, name: &str, r: &Value, fk: &Value) -> Result<()> {
    let to = &fk["reference"];
    let target = to["resource"].as_str().unwrap_or(name);
    let parent = indexed
        .get(target)
        .with_context(|| format!("{name}: unknown foreign key target {target}"))?;
    let left = array(&fk["fields"]);
    let right = array(&to["fields"]);
    ensure!(
        !left.is_empty() && left.len() == right.len(),
        "{name}: unequal foreign key column counts in {fk}"
    );
    for (a, b) in left.iter().zip(right) {
        let (t, e) = column(r, a)?;
        let (u, f) = column(parent, b)?;
        ensure!(
            t == u,
            "{name}.{a} ({t}) and {target}.{b} ({u}): incompatible key types"
        );
        if e.is_string() && f.is_string() && e != f {
            eprintln!("warning: {name}.{a} and {target}.{b} have different entities {e} and {f}");
        }
    }
    let pk = crate::manifest::primary_key(parent)
        .cloned()
        .unwrap_or(Value::Null);
    ensure!(
        array(&parent["schema"]["uniqueKeys"])
            .iter()
            .chain([&pk])
            .any(|k| names(k) == names(&to["fields"])),
        "{name}: {target} has no primary or unique key on {}",
        to["fields"]
    );
    Ok(())
}

/// Drop the unique and foreign keys that do not fit the tables, such as those of
/// a column or a table that restored data lacks.
pub(crate) fn drop_unfit_keys(resources: &mut [Value]) {
    // Foreign keys come last, since they need the keys that are left.
    for kind in ["uniqueKeys", "foreignKeys"] {
        let kept: Vec<Vec<Value>> = {
            let indexed = indexed(resources);
            let fits = |r: &Value, key: &Value| {
                if kind == "uniqueKeys" {
                    let pk = crate::manifest::primary_key(r)
                        .cloned()
                        .unwrap_or(Value::Null);
                    names(key) != names(&pk) && array(key).iter().all(|c| column(r, c).is_ok())
                } else {
                    let name = r["name"].as_str().unwrap_or_default();
                    foreign_key(&indexed, name, r, key).is_ok()
                }
            };
            let kept = |r: &Value| {
                let keys = array(&r["schema"][kind]).iter();
                keys.filter(|key| fits(r, key)).cloned().collect()
            };
            resources.iter().map(kept).collect()
        };
        for (r, kept) in resources.iter_mut().zip(kept) {
            let Some(schema) = r.get_mut("schema").and_then(Value::as_object_mut) else {
                continue;
            };
            if kept.is_empty() {
                schema.shift_remove(kind);
            } else {
                schema.insert(kind.into(), json!(kept));
            }
        }
    }
}

pub(crate) fn validate_keys(resources: &[Value]) -> Result<()> {
    let indexed = indexed(resources);
    for (&name, &r) in &indexed {
        let schema = &r["schema"];
        let pk = crate::manifest::primary_key(r)
            .cloned()
            .unwrap_or(Value::Null);
        let mut seen = BTreeSet::new();
        for uk in array(&schema["uniqueKeys"]) {
            ensure!(
                names(uk) != names(&pk),
                "{name}: unique key {uk} repeats the primary key"
            );
            ensure!(seen.insert(names(uk)), "{name}: duplicate unique key {uk}");
            for c in array(uk) {
                column(r, c)?;
            }
        }
        let mut refs = BTreeSet::new();
        for fk in array(&schema["foreignKeys"]) {
            foreign_key(&indexed, name, r, fk)?;
            ensure!(
                refs.insert(signature(fk, name)),
                "{name}: duplicate foreign key {fk}"
            );
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::descriptions::read;
    use crate::project::Project;
    use std::fs;

    #[test]
    fn legacy_self_reference_and_new_declarations_merge() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let p = Project {
            root: dir.path().to_owned(),
        };
        let doc = json!({"name":"tree","resources":[{"name":"t","path":"t.parquet","schema":{
            "fields":[{"name":"id","type":"integer"},{"name":"parent","type":"integer"},{"name":"code","type":"string"}],
            "primaryKey":"id","foreignKeys":[{"fields":"parent","reference":{"resource":"","fields":"ID"}}]}}]});
        p.write_source(doc.as_object().unwrap())?;
        let yaml = p.root.join("t.fdl.yml");
        fs::write(&yaml, "table: main.t\nunique_keys: [[CODE]]")?;
        let m = read(&p, None)?.manifest()?;
        let schema = &m["resources"][0]["schema"];
        assert_eq!(
            schema["foreignKeys"],
            json!([{"fields":["parent"],"reference":{"fields":["id"]}}])
        );
        assert_eq!(schema["uniqueKeys"], json!([["code"]]));
        fs::write(
            yaml,
            "table: main.t\nforeign_keys: [{fields: [PARENT], reference: {fields: [id]}}]",
        )?;
        let err = read(&p, None).err().unwrap().to_string();
        assert!(
            err.contains("duplicate")
                && err.contains("datapackage.json")
                && err.contains("t.fdl.yml"),
            "{err}"
        );
        Ok(())
    }

    #[test]
    fn reject_invalid_links_even_without_data() {
        let table = json!({"name":"t","schema":{"fields":[{"name":"id","type":"integer"},{"name":"txt","type":"string"}]},"primary_key":["id"]});
        for (fields, reference, msg) in [
            (
                json!(["id"]),
                json!({"fields":["id"],"resource":"gone"}),
                "unknown foreign key target",
            ),
            (
                json!(["id"]),
                json!({"fields":["id","txt"]}),
                "column counts",
            ),
            (
                json!(["missing"]),
                json!({"fields":["id"]}),
                "unknown key column",
            ),
            (
                json!(["txt"]),
                json!({"fields":["id"]}),
                "incompatible key types",
            ),
            (
                json!(["txt"]),
                json!({"fields":["txt"]}),
                "no primary or unique key",
            ),
        ] {
            let mut t = table.clone();
            t["schema"]["foreignKeys"] = json!([{"fields":fields,"reference":reference}]);
            let error = validate_keys(&[t]).unwrap_err().to_string();
            assert!(error.contains(msg), "{error}");
        }
    }
}
