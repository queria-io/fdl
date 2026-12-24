//! `fdl restore`: commit the content of an earlier version again.

use crate::descriptions::{SCHEMAS, qualified};
use crate::diff::{PHYSICAL_FIELD, PHYSICAL_TABLE};
use crate::fetch::KEPT;
use crate::package::{self, Authorship, BASE, CIRCUMSTANCES, Project};
use crate::profile::PROFILE;
use crate::publish::{Listed, version_list};
use crate::push::Host;
use anyhow::{Result, bail};
use serde_json::{Map, Value, json};

/// The commit whose content was restored.
pub const RESTORED: &str = "fdl:restored";

/// Returns the new commit ID. With `data_only`, the descriptions stay those of
/// the latest version.
pub async fn restore(
    project: &Project,
    host: &Host,
    name: &str,
    data_only: bool,
    authorship: Authorship,
) -> Result<String> {
    if authorship.message.is_none() {
        bail!("say why the version is restored");
    }
    let versions = version_list(host).await?;
    let latest = Listed::latest(&versions)?;
    let version = Listed::find(&versions, name)?;
    version.has_data()?;
    if version.commit == latest.commit {
        bail!("{} is already the latest version", version.number);
    }
    let mut manifest = version.manifest(host).await?;
    let now = latest.manifest(host).await?;
    if manifest.get("fdl:id") != now.get("fdl:id") {
        bail!("version {} has another \"fdl:id\"", version.number);
    }
    let kept = manifest.get(KEPT).cloned();
    if data_only {
        manifest = with_descriptions(manifest, &now)?;
    }
    for key in CIRCUMSTANCES {
        manifest.shift_remove(key);
    }
    manifest.insert(RESTORED.into(), json!(version.commit));
    manifest.extend(kept.map(|kept| (KEPT.to_owned(), kept)));
    if data_only {
        manifest.insert(BASE.into(), json!(latest.commit));
    }
    // UUIDv7 sorts by time. The new commit must come after both.
    let parent = project.head()?.max(Some(latest.commit.clone()));
    package::record(project, manifest, parent, authorship)
}

/// Give `source` the tables of a published manifest without their descriptions.
/// Properties that the source gives for a table of the same name are kept.
pub fn use_tables(source: &mut Map<String, Value>, published: &Map<String, Value>) -> Result<()> {
    let given = source.get("resources").and_then(Value::as_array);
    let given: Vec<_> = given.into_iter().flatten().cloned().collect();
    let none = json!({});
    let mut tables = package::resources(published)?;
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
                replace(field, own.unwrap_or(&Map::new()), &PHYSICAL_FIELD);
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

/// The data of `old` with the descriptions of `new`. Schemas, tables and columns
/// that `new` lacks keep their own.
pub fn with_descriptions(
    old: Map<String, Value>,
    new: &Map<String, Value>,
) -> Result<Map<String, Value>> {
    let described = package::resources(new)?;
    let mut resources = package::resources(&old)?;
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
                replace(field, from, &PHYSICAL_FIELD);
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
        let columns: Vec<_> = fields.map(|f| &f["name"]).collect();
        let key = table.get("primary_key").and_then(Value::as_array);
        if key.is_some_and(|key| !key.iter().all(|c| columns.contains(&c))) {
            table.shift_remove("primary_key");
            table.extend(own.map(|key| ("primary_key".to_owned(), key)));
            table.insert("schema".into(), own_schema);
        }
    }
    let mut manifest = new.clone();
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
    manifest.insert("resources".into(), json!(resources));
    Ok(manifest)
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
    }
}
