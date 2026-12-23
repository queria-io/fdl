//! `fdl withdraw`: delete the data of versions that must not stay public.
//!
//! The version list says so first. Each manifest is replaced last, because it
//! names the files to delete: an interrupted run can be repeated.

use crate::descriptions::qualified;
use crate::package::{self, SOURCE};
use crate::profile::PROFILE;
use crate::publish::{DEFAULT, retry_conflicts, versions, write_list};
use crate::push::{Host, catalog_dir, files, manifest_name};
use crate::rest::Catalog;
use crate::store::Store;
use anyhow::{Context, Result, bail, ensure};
use semver::Version;
use serde_json::{Map, Value, json};
use std::collections::{BTreeMap, BTreeSet, HashSet};

/// The reason, in the entry of the version list and in the record that
/// replaces the manifest.
pub const WITHDRAWN: &str = "fdl:withdrawn";
const DELETED: &str = "fdl:deleted";

/// What withdrawing versions does.
#[derive(Clone, Default)]
pub struct Plan {
    /// Versions and the commits whose manifests are still there.
    pub versions: Vec<(Version, String)>,
    /// Commits without a version that read a file to delete.
    pub commits: Vec<String>,
    pub delete: BTreeSet<String>,
    /// Files that a remaining version reads, and that version.
    pub keep: BTreeMap<String, Version>,
    /// The host also has versions of the Python CLI, which are not looked at.
    pub python: bool,
}

/// Work out the plan, and carry it out when `reason` is given.
pub async fn withdraw(host: &Host, targets: &[Version], reason: Option<&str>) -> Result<Plan> {
    if reason.is_some_and(|r| r.trim().is_empty()) {
        bail!("say why the versions are withdrawn");
    }
    let _guard = host.store.lock().await?;
    let store = &host.store;
    let plan = retry_conflicts(|| async move {
        let current = store
            .read(SOURCE)
            .await?
            .with_context(|| format!("nothing is published on host {}", host.name))?;
        let mut list: Value =
            serde_json::from_slice(&current.bytes).context("invalid version list")?;
        let plan = plan(host, &list, targets).await?;
        let Some(reason) = reason else {
            return Ok(Some(plan));
        };
        let before = list.clone();
        let numbers = versions(&list)?.collect::<Result<Vec<_>>>()?;
        let entries = list["resources"].as_array_mut().unwrap();
        for (entry, version) in entries.iter_mut().zip(&numbers) {
            if targets.contains(version) && entry.get(WITHDRAWN).is_none() {
                let entry = entry.as_object_mut().context("invalid version")?;
                entry.insert(WITHDRAWN.into(), json!(reason));
                // Neither is true once the files are gone.
                entry.shift_remove("hash");
                entry.shift_remove("fdl:catalog");
            }
        }
        let done = list == before || write_list(store, Some(current), &list).await?;
        Ok(done.then_some(plan))
    })
    .await?;
    let Some(reason) = reason else {
        return Ok(plan);
    };
    for path in &plan.delete {
        store.delete(path).await?;
    }
    // The versions go last: their manifests lead a repeated run to the commits.
    let versions = plan.versions.iter().map(|(_, id)| id);
    for id in plan.commits.iter().chain(versions) {
        delete_catalog(store, id).await?;
        replace_manifest(store, id, reason, &plan.delete).await?;
    }
    Ok(plan)
}

async fn plan(host: &Host, list: &Value, targets: &[Version]) -> Result<Plan> {
    let store = &host.store;
    let numbers = versions(list)?.collect::<Result<Vec<_>>>()?;
    for target in targets {
        ensure!(
            numbers.contains(target),
            "no version {target} on host {}",
            host.name
        );
    }
    let mut plan = Plan {
        python: !store.list("versions/").await?.is_empty(),
        ..Plan::default()
    };
    let mut listed = HashSet::new();
    let mut remaining = Vec::new();
    for (version, entry) in numbers
        .into_iter()
        .zip(list["resources"].as_array().unwrap())
    {
        let id = entry["fdl:commit"].as_str().context("missing fdl:commit")?;
        uuid::Uuid::parse_str(id).context("invalid commit ID")?;
        listed.insert(id.to_owned());
        if targets.contains(&version) {
            if entry[DEFAULT] == true {
                bail!(
                    "version {version} is the default: publish a version without the data, or run `fdl default <VERSION>` first"
                );
            }
            let manifest = manifest(store, id).await?;
            if manifest.get(WITHDRAWN).is_none() {
                plan.delete.extend(paths(&manifest)?);
                plan.versions.push((version, id.to_owned()));
            }
        } else if entry.get(WITHDRAWN).is_none() {
            remaining.push((version, id));
        }
    }
    let mut read = BTreeMap::new();
    for (version, id) in remaining {
        for path in paths(&manifest(store, id).await?)? {
            read.insert(path, version.clone());
        }
    }
    let (keep, delete) = plan.delete.into_iter().partition(|p| read.contains_key(p));
    plan.delete = delete;
    let keep: BTreeSet<String> = keep;
    // What a commit without a version adds to a deleted file goes with it: its
    // profile sums up the same rows, and no manifest would name it any more.
    let mut added = BTreeSet::new();
    let mut untouched = BTreeSet::new();
    for name in store.list("commits/").await? {
        let Some(id) = name.strip_suffix(".json") else {
            continue;
        };
        if listed.contains(id) || uuid::Uuid::parse_str(id).is_err() {
            continue;
        }
        let manifest = manifest(store, id).await?;
        if let Some(deleted) = manifest.get(DELETED).and_then(Value::as_array) {
            // An interrupted run got this far: record the same files again.
            let deleted = deleted.iter().filter_map(Value::as_str);
            if deleted.clone().any(|p| plan.delete.contains(p)) {
                added.extend(deleted.map(str::to_owned));
            }
            continue;
        }
        let paths = paths(&manifest)?;
        if plan.delete.is_disjoint(&paths) {
            untouched.extend(paths);
        } else {
            plan.commits.push(id.to_owned());
            added.extend(paths);
        }
    }
    added.retain(|p| !read.contains_key(p) && !untouched.contains(p));
    plan.delete.extend(added);
    let version = |p: String| (p.clone(), read[&p].clone());
    plan.keep = keep.into_iter().map(version).collect();
    Ok(plan)
}

async fn manifest(store: &Store, id: &str) -> Result<Map<String, Value>> {
    let object = store
        .read(&manifest_name(id))
        .await?
        .with_context(|| format!("missing manifest of commit {id}"))?;
    serde_json::from_slice(&object.bytes).with_context(|| format!("invalid manifest of {id}"))
}

/// The shared files that a commit reads: data, deletions and profiles.
fn paths(manifest: &Map<String, Value>) -> Result<BTreeSet<String>> {
    let mut out = BTreeSet::new();
    for resource in package::resources(manifest)? {
        for file in files(&resource)? {
            out.insert(file["path"].as_str().context("missing path")?.to_owned());
            if let Some(path) = file.get("deletes").and_then(|d| d["path"].as_str()) {
                out.insert(path.to_owned());
            }
        }
        if let Some(path) = resource.get(PROFILE).and_then(|p| p["path"].as_str()) {
            out.insert(path.to_owned());
        }
    }
    Ok(out)
}

/// Delete the metadata of a commit.
async fn delete_catalog(store: &Store, id: &str) -> Result<()> {
    store.delete_dir(&catalog_dir(id)).await?;
    // Name the responses: `tables` is an object and also the prefix of others,
    // and some stores leave such objects out of a listing.
    let manifest = manifest(store, id).await?;
    let mut catalog = Catalog::default();
    for resource in package::resources(&manifest)? {
        let name = resource["name"].as_str().context("missing name")?;
        catalog.add(&qualified(name), String::new(), Value::Null)?;
    }
    for key in catalog.keys(id) {
        store.delete(&key).await?;
    }
    Ok(())
}

/// A manifest holds the bounds of columns, so it goes too. The record in its
/// place names the deleted files: a push of them is refused, and a mirror can
/// delete its copies.
async fn replace_manifest(
    store: &Store,
    id: &str,
    reason: &str,
    deleted: &BTreeSet<String>,
) -> Result<()> {
    let key = manifest_name(id);
    let old = store
        .read(&key)
        .await?
        .with_context(|| format!("missing {key}"))?;
    let record = json!({ WITHDRAWN: reason, DELETED: deleted });
    ensure!(
        store
            .replace(&key, serde_json::to_vec(&record)?, old.etag.as_deref())
            .await?,
        "{key} changed while withdrawing; run the command again"
    );
    Ok(())
}

/// Refuse to bring back what was withdrawn from a host.
pub async fn check_push(store: &Store, manifest: &Map<String, Value>) -> Result<()> {
    let Some(list) = store.read(SOURCE).await? else {
        return Ok(());
    };
    let list: Value = serde_json::from_slice(&list.bytes).context("invalid version list")?;
    let mut wanted = None;
    for entry in list["resources"].as_array().into_iter().flatten() {
        if entry.get(WITHDRAWN).is_none() {
            continue;
        }
        let id = entry["fdl:commit"].as_str().context("missing fdl:commit")?;
        let record = self::manifest(store, id).await?;
        if wanted.is_none() {
            // Files of `_meta` hold only descriptions and are named by their
            // content, so an unrelated commit can come to the same name.
            let mut paths = paths(manifest)?;
            paths.retain(|p| !p.starts_with("tables/_meta/"));
            wanted = Some(paths);
        }
        let wanted = wanted.as_ref().unwrap();
        for path in record
            .get(DELETED)
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
        {
            if path.as_str().is_some_and(|p| wanted.contains(p)) {
                bail!(
                    "{path} was withdrawn from this host with version {}: {}",
                    entry["fdl:version"].as_str().unwrap_or_default(),
                    entry[WITHDRAWN].as_str().unwrap_or_default()
                );
            }
        }
    }
    Ok(())
}
