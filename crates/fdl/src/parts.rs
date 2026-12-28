//! Combine the data of one manifest with the descriptions of another.

use crate::diff::{PHYSICAL_FIELD, PHYSICAL_TABLE};
use crate::keys::{FOREIGN_KEYS, Table, UNIQUE_KEYS, problems};
use crate::manifest::{
    self, ABOUT, DEFINITIONS, LANGUAGE, LINKS, PROFILE, ROLE, SCHEMAS, TRANSLATION_OF, qualified,
};
use crate::upstream::write_definitions;
use anyhow::Result;
use serde_json::{Map, Value, json};
use std::collections::BTreeSet;

/// Properties of a column that stay with the data: a manifest lists the files that
/// its asset columns name.
const DATA_FIELD: [&str; PHYSICAL_FIELD.len() + 1] = {
    let mut all = [crate::manifest::ASSET; PHYSICAL_FIELD.len() + 1];
    let mut i = 0;
    while i < PHYSICAL_FIELD.len() {
        all[i] = PHYSICAL_FIELD[i];
        i += 1;
    }
    all
};

/// Give `source` the tables of a published manifest without their descriptions.
/// Properties that the source gives for a table of the same name are kept.
pub fn use_tables(source: &mut Map<String, Value>, published: &Map<String, Value>) -> Result<()> {
    let given = source.get("resources").and_then(Value::as_array);
    let given: Vec<_> = given.into_iter().flatten().cloned().collect();
    let none = json!({});
    let mut tables = manifest::tables(published)?;
    for table in &mut tables {
        let name = |v: &Value| v.as_str().map(qualified);
        let from = given
            .iter()
            .find(|r| name(&r["name"]) == name(&table["name"]));
        let from = from.unwrap_or(&none);
        let mut schema = from["schema"].as_object().cloned().unwrap_or_default();
        let mut fields = table["schema"]["fields"].take();
        for field in fields.as_array_mut().into_iter().flatten() {
            let own = from["schema"]["fields"].as_array().into_iter().flatten();
            let own = { own }.find(|f| f["name"] == field["name"]);
            if let Some(field) = field.as_object_mut() {
                let own = own.unwrap_or(&none).as_object();
                replace(field, own.unwrap_or(&Map::new()), &DATA_FIELD);
            }
        }
        schema.insert("fields".into(), fields);
        table.insert("schema".into(), Value::Object(schema));
        replace(
            table,
            from.as_object().unwrap_or(&Map::new()),
            &PHYSICAL_TABLE,
        );
        table.shift_remove(PROFILE);
    }
    source.insert("resources".into(), json!(tables));
    Ok(())
}

/// Keep the keys of a table that hold for its columns.
fn retain(table: &mut Map<String, Value>, kind: &str, holds: impl Fn(&Value) -> bool) {
    let Some(schema) = table.get_mut("schema").and_then(Value::as_object_mut) else {
        return;
    };
    if let Some(keys) = schema.get_mut(kind).and_then(Value::as_array_mut) {
        keys.retain(holds);
        if keys.is_empty() {
            schema.shift_remove(kind);
        }
    }
}

/// The data of `old` with the descriptions of `new`. Schemas, tables and columns
/// that `new` lacks keep their own.
pub fn with_descriptions(
    old: Map<String, Value>,
    new: &Map<String, Value>,
) -> Result<Map<String, Value>> {
    let described = manifest::tables(new)?;
    let mut resources = manifest::tables(&old)?;
    for table in &mut resources {
        // `t` and `main.t` are the same table.
        let name = |r: &Map<String, Value>| r["name"].as_str().map(qualified);
        let Some(from) = described.iter().find(|r| name(r) == name(table)) else {
            continue;
        };
        for field in table["schema"]["fields"]
            .as_array_mut()
            .into_iter()
            .flatten()
        {
            let fields = from["schema"]["fields"].as_array().into_iter().flatten();
            let same = fields.filter_map(Value::as_object);
            if let Some(field) = field.as_object_mut()
                && let Some(from) = { same }.find(|f| f["name"] == field["name"])
            {
                replace(field, from, &DATA_FIELD);
            }
        }
        let own = table.get("primary_key").cloned();
        let own_schema = table["schema"].clone();
        replace(table, from, &PHYSICAL_TABLE);
        if let (Some(schema), Some(from)) =
            (table["schema"].as_object_mut(), from["schema"].as_object())
        {
            replace(schema, from, &["fields"]);
        }
        // A key with a column that the restored data lacks does not hold for it.
        let fields = table["schema"]["fields"].as_array().into_iter().flatten();
        let columns: Vec<_> = fields.map(|f| f["name"].clone()).collect();
        let key = table.get("primary_key").and_then(Value::as_array);
        if key.is_some_and(|key| !key.iter().all(|c| columns.contains(c))) {
            table.shift_remove("primary_key");
            table.extend(own.clone().map(|key| ("primary_key".to_owned(), key)));
            table.insert("schema".into(), own_schema);
        }
        // Nor does a relation of such a column.
        if let Some(relations) = table.get_mut("relations").and_then(Value::as_array_mut) {
            relations.retain(|r| columns.contains(&r["subject"]) && columns.contains(&r["object"]));
            if relations.is_empty() {
                table.shift_remove("relations");
            }
        }
    }
    // A foreign key also depends on the columns and keys of the other table.
    for table in &mut resources {
        let own = Table::of(table);
        retain(table, UNIQUE_KEYS, |key| own.has(key));
    }
    let tables: Vec<_> = { resources.iter() }
        .map(|t| {
            (
                qualified(t["name"].as_str().unwrap_or_default()),
                Table::of(t),
            )
        })
        .collect();
    let before = manifest::tables(&old)?;
    for ((table, (name, own)), before) in resources.iter_mut().zip(&tables).zip(before) {
        retain(table, FOREIGN_KEYS, |key| {
            let target = key["reference"]["resource"].as_str().map(qualified);
            let target = target.as_ref().unwrap_or(name);
            { tables.iter() }
                .find(|(name, _)| name == target)
                .is_some_and(|(_, to)| problems(key, (name, own), (target, to)).is_empty())
        });
        // Nothing has checked the latest keys against the restored data.
        crate::keys::mark(table, &Value::Object(before));
    }
    let mut manifest = new.clone();
    crate::upstream::copy(Some(&old), &mut manifest);
    // A register that the restored data lacks lists nothing.
    for entity in manifest
        .get_mut("entities")
        .and_then(Value::as_array_mut)
        .into_iter()
        .flatten()
        .filter_map(Value::as_object_mut)
    {
        let Some(register) = entity.get_mut("register").and_then(Value::as_object_mut) else {
            continue;
        };
        let table = resources
            .iter()
            .find(|t| t["name"].as_str().map(qualified).as_deref() == register["table"].as_str());
        let has = |column: Option<&Value>| {
            let fields = table.and_then(|t| t["schema"]["fields"].as_array());
            fields.is_some_and(|f| f.iter().any(|f| Some(&f["name"]) == column))
        };
        if !has(register.get("column")) {
            entity.shift_remove("register");
        } else if !has(register.get("label")) {
            register.shift_remove("label");
        }
    }
    let list = |m: &Map<String, Value>| {
        let schemas = m.get(SCHEMAS).and_then(Value::as_array);
        schemas.cloned().unwrap_or_default()
    };
    let mut schemas = list(new);
    for own in list(&old) {
        if !schemas.iter().any(|s| s["name"] == own["name"]) {
            schemas.push(own);
        }
    }
    // In the order of `fdl commit`.
    schemas.sort_by(|a, b| a["name"].as_str().cmp(&b["name"].as_str()));
    schemas.retain(|schema| {
        let name = format!("{}.", schema["name"].as_str().unwrap_or_default());
        let mut used = false;
        for table in &mut resources {
            let table_name = table["name"].as_str().unwrap_or_default();
            if qualified(table_name).starts_with(&name) {
                used = true;
                // A hidden schema hides tables that `new` lacks too.
                if schema["hidden"] == true {
                    table.insert("hidden".into(), json!(true));
                }
            }
        }
        used
    });
    // Profiles show rows, so hidden tables have none.
    for table in &mut resources {
        if table.get("hidden").is_some() {
            table.shift_remove(PROFILE);
        }
    }
    manifest.shift_remove(SCHEMAS);
    if !schemas.is_empty() {
        manifest.insert(SCHEMAS.into(), json!(schemas));
    }
    resources.extend(merged_documents(&old, new, &resources, &schemas)?);
    resources.extend(manifest::assets(&old)?);
    manifest.insert("resources".into(), json!(resources));
    // Columns that are gone use no definition.
    let definers = new.get(DEFINITIONS).and_then(Value::as_array);
    let definers = definers.into_iter().flatten();
    let definers = definers.filter_map(|d| d.as_object().cloned()).collect();
    write_definitions(&mut manifest, definers);
    Ok(manifest)
}

/// The documents of `new`. Schemas and tables that it lacks keep those of `old`,
/// with the files that these link to.
fn merged_documents(
    old: &Map<String, Value>,
    new: &Map<String, Value>,
    tables: &[Map<String, Value>],
    schemas: &[Value],
) -> Result<Vec<Map<String, Value>>> {
    let names = |tables: &[Map<String, Value>], schemas: &[Value]| -> BTreeSet<String> {
        let tables = tables.iter().filter_map(|t| t["name"].as_str());
        let tables: Vec<_> = tables.map(qualified).collect();
        let schemas = schemas.iter().filter_map(|s| s["name"].as_str());
        let mut names: BTreeSet<_> = schemas.map(str::to_owned).collect();
        names.extend(
            tables
                .iter()
                .filter_map(|t| Some(t.split_once('.')?.0.into())),
        );
        names.extend(tables);
        names.insert(String::new());
        names
    };
    let described = new.get(SCHEMAS).and_then(Value::as_array);
    let described = names(
        &manifest::tables(new)?,
        described.map_or(&[], Vec::as_slice),
    );
    let present = names(tables, schemas);
    // Keep only the subjects that count.
    let about = |documents: Vec<Map<String, Value>>, counts: &dyn Fn(&str) -> bool| {
        let documents = documents.into_iter().map(|mut document| {
            if let Some(about) = document.get_mut(ABOUT).and_then(Value::as_array_mut) {
                about.retain(|s| s.as_str().is_some_and(counts));
                if about.is_empty() {
                    document.shift_remove(ABOUT);
                    document.shift_remove(ROLE);
                }
            }
            document
        });
        documents.collect::<Vec<_>>()
    };
    let documents = |manifest| -> Result<Vec<_>> {
        let mut documents = manifest::documents(manifest)?;
        documents.retain(|d| !crate::manifest::is_asset(d));
        Ok(documents)
    };
    let latest = about(documents(new)?, &|s| present.contains(s));
    let own = about(documents(old)?, &|s| {
        present.contains(s) && !described.contains(s)
    });
    // Start from the documents that are about something, and follow the links.
    let mut pending: Vec<_> = { latest.iter().chain(&own) }
        .filter(|d| d.contains_key(ABOUT))
        .filter_map(|d| d["name"].as_str())
        .collect();
    let mut documents: Vec<Map<String, Value>> = Vec::new();
    while let Some(name) = pending.pop() {
        if documents.iter().any(|d| d["name"] == name) {
            continue;
        }
        let find = |side: &'_ [Map<String, Value>]| side.iter().position(|d| d["name"] == name);
        let (side, at) = match (find(&latest), find(&own)) {
            (Some(at), _) => (&latest, at),
            (None, Some(at)) => (&own, at),
            _ => continue,
        };
        let links = side[at].get(LINKS).and_then(Value::as_array);
        pending.extend(links.into_iter().flatten().filter_map(Value::as_str));
        // A guide brings the translations that it had there.
        let translations = { side.iter() }.filter(|d| d.get(TRANSLATION_OF) == Some(&json!(name)));
        pending.extend(translations.filter_map(|d| d["name"].as_str()));
        documents.push(side[at].clone());
    }
    // A translation that is only linked stays without its guide, as any other file.
    let names: BTreeSet<_> = documents.iter().map(|d| d["name"].to_string()).collect();
    for document in &mut documents {
        if { document.get(TRANSLATION_OF) }.is_some_and(|of| !names.contains(&of.to_string())) {
            document.shift_remove(TRANSLATION_OF);
            document.shift_remove(LANGUAGE);
        }
    }
    documents.sort_by(|a, b| a["name"].as_str().cmp(&b["name"].as_str()));
    Ok(documents)
}

/// Take all properties but `physical` ones from `from`.
fn replace(to: &mut Map<String, Value>, from: &Map<String, Value>, physical: &[&str]) {
    to.retain(|key, _| physical.contains(&key.as_str()));
    let described = from.iter().filter(|(k, _)| !physical.contains(&k.as_str()));
    to.extend(described.map(|(k, v)| (k.clone(), v.clone())));
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::manifest::UNCHECKED;

    #[test]
    fn schemas_are_merged_in_order() {
        let package = |tables: &[&str], schemas: Value| {
            let tables: Vec<_> = tables
                .iter()
                .map(|t| json!({"name": t, "schema": {"fields": []}}))
                .collect();
            let package = json!({"resources": tables, SCHEMAS: schemas});
            package.as_object().unwrap().clone()
        };
        let old = package(
            &["aa.t", "main.t"],
            json!([{"name": "aa", "title": "Own"}, {"name": "main", "title": "Old"}]),
        );
        let new = package(
            &["main.t", "gone.t"],
            json!([{"name": "gone"}, {"name": "main", "title": "New"}]),
        );
        let merged = with_descriptions(old, &new).unwrap();
        assert_eq!(
            merged[SCHEMAS],
            json!([{"name": "aa", "title": "Own"}, {"name": "main", "title": "New"}])
        );
    }

    #[test]
    fn guides_bring_their_translations() {
        let table = json!({"name": "main.a", "schema": {"fields": []}});
        let package = |documents: Value| {
            let mut resources = vec![table.clone()];
            resources.extend(documents.as_array().unwrap().iter().cloned());
            json!({ "resources": resources })
                .as_object()
                .unwrap()
                .clone()
        };
        let new = package(json!([
            {"name": "README.md", "path": "assets/x", ABOUT: [""], ROLE: "guide"},
            {"name": "README.ja.md", "path": "assets/x", TRANSLATION_OF: "README.md",
             "fdl:language": "ja", LINKS: ["ja.png"]},
            {"name": "ja.png", "path": "assets/x"},
            {"name": "gone.ja.md", "path": "assets/x", TRANSLATION_OF: "gone.md",
             "fdl:language": "ja"},
        ]));
        let merged = with_descriptions(package(json!([])), &new).unwrap();
        let merged = manifest::documents(&merged).unwrap();
        let names: Vec<_> = merged.iter().map(|d| d["name"].clone()).collect();
        assert_eq!(json!(names), json!(["README.ja.md", "README.md", "ja.png"]));

        // The latest version has no translation, or only links to one.
        let guide = json!({"name": "README.md", "path": "assets/x", ABOUT: [""], ROLE: "guide"});
        let merged = with_descriptions(new.clone(), &package(json!([guide]))).unwrap();
        assert_eq!(manifest::documents(&merged).unwrap().len(), 1);
        let linked = package(json!([
            {"name": "a.md", "path": "assets/x", ABOUT: [""], LINKS: ["b.fdl.ja.md"]},
            {"name": "b.fdl.md", "path": "assets/x", ABOUT: ["main.b"], ROLE: "guide"},
            {"name": "b.fdl.ja.md", "path": "assets/x", TRANSLATION_OF: "b.fdl.md",
             "fdl:language": "ja"},
        ]));
        let merged = with_descriptions(package(json!([])), &linked).unwrap();
        let merged = manifest::documents(&merged).unwrap();
        assert_eq!(merged.len(), 2);
        assert_eq!(
            json!(merged[1]),
            json!({"name": "b.fdl.ja.md", "path": "assets/x"})
        );
    }

    #[test]
    fn documents_follow_what_they_are_about() {
        let package = |tables: &[&str], documents: &[(&str, &[&str], &[&str])]| {
            let tables = { tables.iter() }.map(|t| json!({"name": t, "schema": {"fields": []}}));
            let documents = documents.iter().map(|(name, about, links)| {
                let mut document = json!({"name": name, "path": "assets/x", LINKS: links});
                if !about.is_empty() {
                    document[ABOUT] = json!(about);
                    document[ROLE] = json!("guide");
                }
                document
            });
            let resources: Vec<_> = tables.chain(documents).collect();
            json!({ "resources": resources })
                .as_object()
                .unwrap()
                .clone()
        };
        let old = package(
            &["main.a", "old.b"],
            &[
                ("a.md", &["main.a"], &["draft.png"]),
                ("b.md", &["old.b", "main.a"], &["b.png", "b2.md"]),
                ("b.png", &[], &[]),
                ("b2.md", &[], &["b3.png"]),
                ("b3.png", &[], &[]),
                ("draft.png", &[], &[]),
                ("README.md", &[""], &["draft.png"]),
            ],
        );
        let new = package(
            &["main.a", "main.c"],
            &[
                ("c.md", &["main.c"], &["c.png"]),
                ("d.md", &["main.c"], &[]),
                ("c.png", &[], &[]),
                ("ac.md", &["main.a", "main.c"], &["d.md"]),
                ("README.md", &[""], &["new.png"]),
                ("new.png", &[], &[]),
            ],
        );
        let merged = with_descriptions(old, &new).unwrap();
        let merged: Vec<_> = manifest::documents(&merged)
            .unwrap()
            .iter()
            .map(|d| {
                assert_eq!(d.contains_key(ABOUT), d.contains_key(ROLE));
                json!([d["name"], d.get(ABOUT)])
            })
            .collect();
        // The dropped a.md stays dropped, c.md is about a table that is gone, and
        // nothing that is kept links to draft.png.
        assert_eq!(
            json!(merged),
            json!([
                ["README.md", [""]],
                ["ac.md", ["main.a"]],
                ["b.md", ["old.b"]],
                ["b.png", null],
                ["b2.md", null],
                ["b3.png", null],
                ["d.md", null],
                ["new.png", null]
            ])
        );
    }

    #[test]
    fn descriptions_come_from_the_latest_version() {
        let package = |columns: &[&str], extra: Value| {
            let fields: Vec<_> = columns.iter().map(|c| json!({"name": c})).collect();
            let mut table = json!({"name": "t", "schema": {"fields": fields}});
            let extra = extra.as_object().unwrap().clone();
            table.as_object_mut().unwrap().extend(extra);
            let package = json!({"resources": [table]});
            package.as_object().unwrap().clone()
        };
        let old = package(
            &["x"],
            json!({"primary_key": ["x"], "title": "Old", "fdl:lastColumnId": 1, PROFILE: {}}),
        );
        let mut renamed = package(&["x"], json!({"title": "New"}));
        renamed["resources"][0]["name"] = json!("main.t");
        let restored = with_descriptions(old.clone(), &renamed).unwrap();
        assert_eq!(restored["resources"][0]["title"], "New");
        for (columns, latest, expected) in [
            // Dropped descriptions stay dropped, and a hidden table has no profile.
            (
                &["x"][..],
                json!({"hidden": true, "fdl:lastColumnId": 2}),
                json!({"hidden": true, "fdl:lastColumnId": 1}),
            ),
            // The latest key names a column that the old data lacks.
            (
                &["x", "y"],
                json!({"primary_key": ["x", "y"], "title": "New"}),
                json!({"primary_key": ["x"], "title": "New", "fdl:lastColumnId": 1, PROFILE: {}}),
            ),
        ] {
            let restored = with_descriptions(old.clone(), &package(columns, latest)).unwrap();
            assert_eq!(restored, package(&["x"], expected));
        }
        // The mark stays until something checks the latest key against the old data.
        let checked = json!({"primary_key": ["x"]});
        let unchecked = |key: &str| json!({"primary_key": [key], UNCHECKED: ["primary_key"]});
        for (old, latest, expected) in [
            (
                checked.clone(),
                json!({"primary_key": ["y"]}),
                unchecked("y"),
            ),
            (unchecked("x"), checked, unchecked("x")),
            (unchecked("x"), json!({}), json!({})),
        ] {
            let columns = ["x", "y"];
            let latest = package(&columns, latest);
            let restored = with_descriptions(package(&columns, old), &latest).unwrap();
            assert_eq!(restored, package(&columns, expected));
        }
        // Nor does a relation of a column that the old data lacks hold for it.
        let relation = |object: &str| json!({"subject": "x", "property": "p", "object": object});
        let latest = package(
            &["x", "y", "z"],
            json!({"relations": [relation("y"), relation("z")]}),
        );
        for (columns, expected) in [
            (&["x", "y"][..], json!({"relations": [relation("y")]})),
            (&["x"], json!({})),
        ] {
            let restored = with_descriptions(package(columns, json!({})), &latest).unwrap();
            assert_eq!(restored, package(columns, expected));
        }
        // A register needs its table and its column, and loses a label that is gone.
        let register = json!({"table": "main.t", "column": "x", "label": "y"});
        let mut latest = package(&["x", "y"], json!({}));
        latest.insert(
            "entities".into(),
            json!([{"name": "e", "register": register}]),
        );
        for (columns, expected) in [
            (&["x", "y"][..], latest["entities"].clone()),
            (
                &["x"],
                json!([{"name": "e", "register": {"table": "main.t", "column": "x"}}]),
            ),
            (&["y"], json!([{"name": "e"}])),
        ] {
            let restored = with_descriptions(package(columns, json!({})), &latest).unwrap();
            assert_eq!(restored["entities"], expected);
        }
    }

    #[test]
    fn foreign_keys_hold_for_the_restored_tables() {
        let table = |name: &str, columns: &[&str], extra: Value, schema: Value| {
            let fields: Vec<_> = { columns.iter() }
                .map(|c| json!({"name": c, "type": "integer"}))
                .collect();
            let mut table = json!({"name": name, "schema": {"fields": fields}});
            let list = |v: Value| v.as_object().unwrap().clone();
            table.as_object_mut().unwrap().extend(list(extra));
            { table["schema"].as_object_mut().unwrap() }.extend(list(schema));
            table
        };
        let package = |tables: &[Value]| {
            let package = json!({ "resources": tables });
            package.as_object().unwrap().clone()
        };
        let keys = |key: &str| json!({"foreignKeys": [{"fields": [key], "reference": {"resource": "b", "fields": ["id"]}}]});
        let identified = json!({"primary_key": ["id"]});
        let latest = package(&[
            table("a", &["x", "y"], json!({}), keys("y")),
            table(
                "b",
                &["id"],
                identified.clone(),
                json!({"uniqueKeys": [["id"]]}),
            ),
        ]);
        let b = || table("b", &["id"], json!({}), json!({}));
        let restore = |tables: &[Value]| {
            let restored = with_descriptions(package(tables), &latest).unwrap();
            let a = &restored["resources"][0];
            (
                a["schema"].get("foreignKeys").cloned(),
                a.get(UNCHECKED).cloned(),
            )
        };
        let a = |schema: Value| table("a", &["x", "y"], json!({}), schema);
        let (kept, mark) = restore(&[a(json!({})), b()]);
        assert_eq!(kept.as_ref(), Some(&keys("y")["foreignKeys"]));
        assert_eq!(mark, Some(json!(["foreign_keys"])));
        // The same key was checked against the same data.
        assert_eq!(restore(&[a(keys("y")), b()]), (kept, None));
        for tables in [
            // Without the column, the other table, its column, or a column of the same type.
            vec![table("a", &["x"], json!({}), json!({})), b()],
            vec![a(json!({}))],
            vec![a(json!({})), table("b", &["n"], json!({}), json!({}))],
            vec![a(json!({})), {
                let mut b = b();
                b["schema"]["fields"][0]["type"] = json!("string");
                b
            }],
        ] {
            assert_eq!(restore(&tables), (None, None));
        }
        let restored = with_descriptions(package(&[a(json!({})), b()]), &latest).unwrap();
        let b = &restored["resources"][1];
        assert_eq!(b[UNCHECKED], json!(["primary_key", "unique_keys"]));
    }
}
