//! `fdl restore`: commit the content of an earlier version again.

use crate::diff::{PHYSICAL_FIELD, PHYSICAL_TABLE};
use crate::package::{self, Authorship, CIRCUMSTANCES, Project};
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
        let Some(from) = described.iter().find(|r| r["name"] == table["name"]) else {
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
        let mut key = from.get("primary_key").and_then(Value::as_array);
        let fields = table["schema"]["fields"].as_array();
        let known = |c: &Value| fields.is_some_and(|fields| fields.iter().any(|f| f["name"] == *c));
        key = key.filter(|key| key.iter().all(known));
        let own = table.get("primary_key").cloned();
        let key = key.cloned().map(Value::Array).or(own);
        replace(table, from, &PHYSICAL_TABLE);
        table.shift_remove("primary_key");
        if let Some(key) = key {
            table.insert("primary_key".into(), key);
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
