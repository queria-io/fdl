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
        Ok(crate::rest::sync_default(&host.store)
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

    // Restoring an old version list must never allow a published number to
    // identify a different commit. Keep the schema comparison on the live list.
    let mut used: HashSet<_> = live.into_iter().collect();
    for key in store.history().await? {
        let object = store
            .read(&key)
            .await?
            .with_context(|| format!("missing history {key}"))?;
        let old: Value = serde_json::from_slice(&object.bytes)
            .with_context(|| format!("invalid history {key}"))?;
        for v in versions(&old)? {
            used.insert(v?);
        }
    }
    let version = unused_version(candidate, &used);
    for e in entries.iter_mut() {
        if let Some(o) = e.as_object_mut() {
            o.remove("fdl:default");
        }
    }
    entries.push(json!({
        "name": version.to_string(),
        "profile": "data-package",
        "format": "json",
        "path": path,
        "hash": format!("sha256:{hash}"),
        "fdl:version": version.to_string(),
        "fdl:commit": id,
        "fdl:catalog": catalog_dir(id),
        "fdl:default": true,
    }));
    let mut bytes = serde_json::to_vec_pretty(&list)?;
    bytes.push(b'\n');
    let written = match current {
        None => store.create(SOURCE, bytes).await?,
        Some(old) => {
            let time = chrono::Utc::now().format("%Y%m%dT%H%M%S%.9fZ");
            let backup = format!("history/{time}.{SOURCE}");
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
/// when one is added, patch otherwise.
pub fn difference(previous: &Map<String, Value>, next: &Map<String, Value>) -> Result<Level> {
    let columns = |m: &Map<String, Value>| -> Result<HashMap<String, HashMap<String, String>>> {
        let mut tables = HashMap::new();
        for r in package::resources(m)? {
            let name = r
                .get("name")
                .and_then(Value::as_str)
                .unwrap_or_default()
                .to_string();
            let fields = r
                .get("schema")
                .and_then(|s| s.get("fields"))
                .and_then(Value::as_array)
                .map(|fs| {
                    fs.iter()
                        .filter_map(|f| {
                            Some((
                                f.get("name")?.as_str()?.to_string(),
                                f.get("fdl:type")?.as_str()?.to_string(),
                            ))
                        })
                        .collect()
                })
                .unwrap_or_default();
            tables.insert(name, fields);
        }
        Ok(tables)
    };
    let (before, after) = (columns(previous)?, columns(next)?);
    let mut level = Level::Patch;
    for (table, cols) in &before {
        let Some(new_cols) = after.get(table) else {
            return Ok(Level::Major);
        };
        for (col, kind) in cols {
            match new_cols.get(col) {
                Some(k) if k == kind => {}
                _ => return Ok(Level::Major),
            }
        }
        if new_cols.len() > cols.len() {
            level = Level::Minor;
        }
    }
    if after.len() > before.len() {
        level = Level::Minor;
    }
    Ok(level)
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
    fn skip_versions_reserved_in_history() -> Result<()> {
        let list = json!({"resources":[{"fdl:version":"1.0.0"}]});
        let history = json!({"resources":[{"fdl:version":"1.0.1"},{"fdl:version":"1.0.2"}]});
        let used = versions(&list)?
            .chain(versions(&history)?)
            .collect::<Result<_>>()?;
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
