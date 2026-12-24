//! `fdl restore`: commit the content of an earlier version again.

use crate::descriptions::qualified;
use crate::diff::{PHYSICAL_FIELD, PHYSICAL_TABLE};
use crate::package::{self, Authorship, CIRCUMSTANCES, Project};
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
    if version.commit == latest.commit {
        bail!("{} is already the latest version", version.number);
    }
    let mut manifest = version.manifest(host).await?;
    let now = latest.manifest(host).await?;
    if manifest.get("fdl:id") != now.get("fdl:id") {
        bail!("version {} has another \"fdl:id\"", version.number);
    }
    if data_only {
        manifest = with_descriptions(manifest, &now)?;
    }
    for key in CIRCUMSTANCES {
        manifest.shift_remove(key);
    }
    manifest.insert(RESTORED.into(), json!(version.commit));
    // UUIDv7 sorts by time. The new commit must come after both.
    let parent = project.head()?.max(Some(latest.commit.clone()));
    package::record(project, manifest, parent, authorship)
}

/// The data of `old` with the descriptions of `new`. Tables and columns that
/// `new` lacks keep their own.
fn with_descriptions(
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
        replace(table, from, &PHYSICAL_TABLE);
        // A key with a column that the restored data lacks does not hold for it.
        let fields = table["schema"]["fields"].as_array().into_iter().flatten();
        let columns: Vec<_> = fields.map(|f| &f["name"]).collect();
        let key = table.get("primary_key").and_then(Value::as_array);
        if key.is_some_and(|key| !key.iter().all(|c| columns.contains(&c))) {
            table.shift_remove("primary_key");
            table.extend(own.map(|key| ("primary_key".to_owned(), key)));
        }
        // Profiles show rows, so hidden tables have none.
        if table.get("hidden").is_some() {
            table.shift_remove(PROFILE);
        }
    }
    let mut manifest = new.clone();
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
