//! `fdl publish`: give a pushed commit a version and list it in the version list.

use crate::package::{self, Project, SOURCE};
use crate::push::{Host, catalog_dir, manifest_name};
use anyhow::{Context, Result, bail};
use semver::Version;
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet};

const MAX_RETRIES: usize = 5;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Level {
    Patch,
    Minor,
    Major,
}

/// Publish commit `id` on `host`. `at_least` raises the level chosen from the
/// schema difference; it cannot lower it.
pub async fn publish(
    project: &Project,
    host: &Host,
    id: &str,
    at_least: Option<Level>,
) -> Result<Version> {
    uuid::Uuid::parse_str(id).context("invalid commit ID")?;
    let _guard = host.store.lock().await?;
    let path = manifest_name(id);
    let remote = host.store.read(&path).await?.with_context(|| {
        format!(
            "commit {id} is not on host {}; run `fdl push` first",
            host.name
        )
    })?;
    let hash = package::sha256_file(&project.commit_dir(id).join(SOURCE))?;
    if hash != hex::encode(Sha256::digest(&remote.bytes)) {
        bail!(
            "commit {id} on host {} differs from the local commit (SHA-256 mismatch)",
            host.name
        );
    }
    let manifest: Map<String, Value> = serde_json::from_slice(&remote.bytes)?;
    let version = retry_conflicts(|| publish_once(host, id, &manifest, &hash, at_least)).await?;
    retry_conflicts(|| async {
        Ok(crate::rest::sync_default(&host.store, &host.url)
            .await?
            .then_some(version.clone()))
    })
    .await
    .context("version listed but catalog update failed; retry publish")
}

// Only a failed write precondition warrants rebuilding the version list.
// Propagate transport errors and unsupported conditional writes immediately.
async fn retry_conflicts<F, Fut>(mut attempt: F) -> Result<Version>
where
    F: FnMut() -> Fut,
    Fut: Future<Output = Result<Option<Version>>>,
{
    for _ in 0..=MAX_RETRIES {
        if let Some(version) = attempt().await? {
            return Ok(version);
        }
    }
    bail!("conditional write conflict after {MAX_RETRIES} retries")
}

fn versions(list: &Value) -> Result<impl Iterator<Item = Result<Version>> + '_> {
    Ok(list["resources"]
        .as_array()
        .context("version list has no resources")?
        .iter()
        .map(|entry| {
            let v = entry["fdl:version"]
                .as_str()
                .context("missing fdl:version")?;
            Version::parse(v).context("invalid fdl:version")
        }))
}

fn unused_version(mut candidate: Version, used: &HashSet<Version>) -> Version {
    while used.contains(&candidate) {
        candidate = bump(&candidate, Level::Patch);
    }
    candidate
}

async fn publish_once(
    host: &Host,
    id: &str,
    manifest: &Map<String, Value>,
    hash: &str,
    at_least: Option<Level>,
) -> Result<Option<Version>> {
    let store = &host.store;
    let current = store.read(SOURCE).await?;
    let mut list: Value = match &current {
        Some(object) => serde_json::from_slice(&object.bytes).context("invalid version list")?,
        None => json!({
            "name":manifest.get("name").cloned().unwrap_or(json!("dataset")),
            "profile":"data-package-catalog",
            "resources":[],
        }),
    };
    let path = manifest_name(id);
    let live = versions(&list)?.collect::<Result<Vec<_>>>()?;
    let entries = list["resources"]
        .as_array_mut()
        .context("version list has no resources")?;
    if let Some(i) = entries.iter().position(|entry| entry["path"] == path) {
        return Ok(Some(live[i].clone()));
    }

    let candidate = match live.iter().zip(entries.iter()).max_by_key(|(v, _)| *v) {
        None => Version::new(1, 0, 0),
        Some((v, entry)) => {
            let prev_path = entry["path"].as_str().context("entry without path")?;
            let previous = store
                .read(prev_path)
                .await?
                .with_context(|| format!("missing published manifest {prev_path}"))?;
            let previous = serde_json::from_slice(&previous.bytes)?;
            let level = difference(&previous, manifest)?;
            bump(v, level.max(at_least.unwrap_or(Level::Patch)))
        }
    };

    // Published versions stay in the list, withdrawn ones included, so the
    // live list alone keeps a number from naming a different commit.
    let used: HashSet<_> = live.into_iter().collect();
    let version = unused_version(candidate, &used);
    for e in entries.iter_mut() {
        if let Some(o) = e.as_object_mut() {
            o.remove("fdl:default");
        }
    }
    let mut entry = json!({
        "name": version.to_string(),
        "profile": "data-package",
        "format": "json",
        "path": path,
        "hash": format!("sha256:{hash}"),
        "fdl:version": version.to_string(),
        "fdl:commit": id,
        "fdl:catalog": catalog_dir(id),
        "fdl:default": true,
        "fdl:published": package::now_rfc3339(),
    });
    // Copied so that readers can show the history from the list alone.
    for key in ["created", "fdl:author", "fdl:message"] {
        if let Some(value) = manifest.get(key) {
            entry[key] = value.clone();
        }
    }
    entries.push(entry);
    let mut bytes = serde_json::to_vec_pretty(&list)?;
    bytes.push(b'\n');
    let written = match current {
        None => store.create(SOURCE, bytes).await?,
        Some(old) => {
            let time = chrono::Utc::now().format("%Y%m%dT%H%M%S%.9fZ");
            let backup = format!("history/{time}.json");
            if !store.create(&backup, old.bytes).await? {
                return Ok(None);
            }
            store.replace(SOURCE, bytes, old.etag.as_deref()).await?
        }
    };
    Ok(written.then_some(version))
}

fn bump(v: &Version, level: Level) -> Version {
    match level {
        Level::Major => Version::new(v.major + 1, 0, 0),
        Level::Minor => Version::new(v.major, v.minor + 1, 0),
        Level::Patch => Version::new(v.major, v.minor, v.patch + 1),
    }
}

/// Major when a table or column is removed or a column type changes, minor
/// when one is added, patch otherwise. Fields of a struct count as columns.
pub fn difference(previous: &Map<String, Value>, next: &Map<String, Value>) -> Result<Level> {
    let (before, after) = (package::resources(previous)?, package::resources(next)?);
    let tables = |list: &[Map<String, Value>]| -> HashMap<String, Value> {
        list.iter()
            .map(|r| {
                let name = r.get("name").and_then(Value::as_str).unwrap_or_default();
                let fields = r.get("schema").map_or(Value::Null, |s| s["fields"].clone());
                (name.to_owned(), fields)
            })
            .collect()
    };
    let (before, after) = (tables(&before), tables(&after));
    let mut level = Level::Patch;
    for (table, fields) in &before {
        let Some(new) = after.get(table) else {
            return Ok(Level::Major);
        };
        level = level.max(fields_difference(fields, new));
    }
    if after.len() > before.len() {
        level = level.max(Level::Minor);
    }
    Ok(level)
}

fn fields_difference(before: &Value, after: &Value) -> Level {
    let list = |v: &Value| v.as_array().cloned().unwrap_or_default();
    let (before, after) = (list(before), list(after));
    let mut level = if after.len() > before.len() {
        Level::Minor
    } else {
        Level::Patch
    };
    for field in &before {
        level = level.max(match after.iter().find(|f| f["name"] == field["name"]) {
            Some(new) => type_difference(field, new),
            None => Level::Major,
        });
    }
    level
}

fn type_difference(before: &Value, after: &Value) -> Level {
    if before["fdl:type"] != after["fdl:type"] {
        return Level::Major;
    }
    ["fdl:element", "fdl:key", "fdl:value"]
        .into_iter()
        .filter(|key| before.get(key).is_some() || after.get(key).is_some())
        .map(|key| type_difference(&before[key], &after[key]))
        .chain([fields_difference(
            &before["fdl:fields"],
            &after["fdl:fields"],
        )])
        .max()
        .unwrap()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pkg(tables: &[(&str, &[(&str, &str)])]) -> Map<String, Value> {
        let resources: Vec<Value> = tables
            .iter()
            .map(|(t, cols)| {
                let fields: Vec<Value> = cols
                    .iter()
                    .map(|(n, k)| json!({"name": n, "fdl:type": k}))
                    .collect();
                json!({"name": t, "schema": {"fields": fields}})
            })
            .collect();
        json!({"resources": resources}).as_object().unwrap().clone()
    }

    #[test]
    fn skip_versions_already_in_the_list() -> Result<()> {
        // Withdrawn versions stay listed, so their numbers stay taken.
        let list = json!({"resources":[
            {"fdl:version":"1.0.0"},
            {"fdl:version":"1.0.1","fdl:withdrawn":true},
            {"fdl:version":"1.0.2"}
        ]});
        let used = versions(&list)?.collect::<Result<_>>()?;
        assert_eq!(
            unused_version(Version::new(1, 0, 0), &used),
            Version::new(1, 0, 3)
        );
        assert_eq!(
            unused_version(Version::new(2, 0, 0), &used),
            Version::new(2, 0, 0)
        );
        Ok(())
    }

    #[test]
    fn levels_of_nested_types() {
        let field = |name: &str, kind: &str| json!({"name": name, "fdl:type": kind});
        let of = |fields: &[Value]| {
            let element = json!({"fdl:type": "struct", "fdl:fields": fields});
            let list = json!({"name": "l", "fdl:type": "list", "fdl:element": element});
            json!({"resources": [{"name": "t", "schema": {"fields": [list]}}]})
                .as_object()
                .unwrap()
                .clone()
        };
        let (a, b) = (field("a", "int"), field("b", "string"));
        let one = of(std::slice::from_ref(&a));
        let two = of(&[a, b]);
        assert_eq!(difference(&one, &one).unwrap(), Level::Patch);
        assert_eq!(difference(&one, &two).unwrap(), Level::Minor);
        assert_eq!(difference(&two, &one).unwrap(), Level::Major);
        let changed = of(&[field("a", "long")]);
        assert_eq!(difference(&one, &changed).unwrap(), Level::Major);
    }

    #[tokio::test(flavor = "current_thread")]
    async fn retries_only_precondition_conflicts() {
        let mut attempts = 0;
        let result = retry_conflicts(|| {
            attempts += 1;
            std::future::ready(Ok(None))
        })
        .await;
        assert!(result.is_err());
        assert_eq!(attempts, MAX_RETRIES + 1);

        let mut attempts = 0;
        let result = retry_conflicts(|| {
            attempts += 1;
            std::future::ready(Err(anyhow::anyhow!("conditional writes unsupported")))
        })
        .await;
        assert!(result.is_err());
        assert_eq!(attempts, 1);
    }

    #[test]
    fn levels() {
        let base = pkg(&[("a", &[("x", "int")])]);
        assert_eq!(difference(&base, &base).unwrap(), Level::Patch);
        assert_eq!(
            difference(&base, &pkg(&[("a", &[("x", "int"), ("y", "string")])])).unwrap(),
            Level::Minor
        );
        assert_eq!(
            difference(&base, &pkg(&[("a", &[("x", "int")]), ("b", &[])])).unwrap(),
            Level::Minor
        );
        assert_eq!(
            difference(&base, &pkg(&[("a", &[("x", "long")])])).unwrap(),
            Level::Major
        );
        assert_eq!(
            difference(&base, &pkg(&[("a", &[])])).unwrap(),
            Level::Major
        );
        assert_eq!(
            difference(&base, &pkg(&[("b", &[("x", "int")])])).unwrap(),
            Level::Major
        );
    }
}
