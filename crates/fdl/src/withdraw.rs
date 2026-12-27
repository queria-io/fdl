//! `fdl withdraw`: delete the data of versions that must not stay public.
//!
//! The version list says so first. Each manifest is replaced last, because it
//! names the files to delete: an interrupted run can be repeated.

use crate::host::Host;
use crate::manifest::{self, DELETED, WITHDRAWN, all_paths, catalog_dir, manifest_name};
use crate::releases::{self, Recorded};
use crate::store::Store;
use crate::versions::{
    Listed, check_expired, read_list, retry_conflicts, stored_manifest, write_list,
};
use anyhow::{Context, Result, bail, ensure};
use semver::Version;
use serde_json::{Map, Value, json};
use std::collections::{BTreeMap, BTreeSet, HashSet};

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
    /// Expired versions that read a file to delete. Their manifests stay.
    pub expired: Vec<Version>,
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
        let recorded = Recorded::read(store).await?;
        let (current, mut list) = read_list(host).await?;
        let versions = Listed::read(&list)?;
        recorded.check(&versions)?;
        let plan = plan(host, &versions, targets).await?;
        let Some(reason) = reason else {
            return Ok(Some(plan));
        };
        let before = list.clone();
        for version in &versions {
            if targets.contains(&version.number) && version.withdrawn.is_none() {
                let entry = &mut list["resources"][version.position];
                let entry = entry.as_object_mut().context("invalid version")?;
                entry.insert(WITHDRAWN.into(), json!(reason));
                // Neither is true once the files are gone.
                entry.shift_remove("hash");
                entry.shift_remove("fdl:catalog");
                entry.shift_remove(crate::manifest::EXPIRING);
            }
        }
        let done = list == before || write_list(store, Some(current), &list).await?;
        Ok(done.then_some(plan))
    })
    .await?;
    let Some(reason) = reason else {
        return Ok(plan);
    };
    releases::record(host).await?;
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

async fn plan(host: &Host, versions: &[Listed], targets: &[Version]) -> Result<Plan> {
    let store = &host.store;
    for target in targets {
        ensure!(
            versions.iter().any(|v| v.number == *target),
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
    let latest = Listed::latest(versions)?;
    for entry in versions {
        let (version, id) = (&entry.number, entry.commit.as_str());
        uuid::Uuid::parse_str(id).context("invalid commit ID")?;
        listed.insert(id.to_owned());
        if targets.contains(version) {
            if *version == latest.number {
                bail!("version {version} is the latest: publish a version without the data first");
            }
            let manifest = stored_manifest(store, id).await?;
            if manifest.get(WITHDRAWN).is_none() {
                plan.delete.extend(all_paths(&manifest)?);
                plan.versions.push((version.clone(), id.to_owned()));
            }
        } else if entry.withdrawn.is_none() && entry.expired.is_none() {
            remaining.push((version, id));
        }
    }
    let mut read = BTreeMap::new();
    for (version, id) in remaining {
        for path in all_paths(&stored_manifest(store, id).await?)? {
            read.insert(path, version.clone());
        }
    }
    let (keep, delete) = plan.delete.into_iter().partition(|p| read.contains_key(p));
    plan.delete = delete;
    let keep: BTreeSet<String> = keep;
    for entry in versions {
        if entry.expired.is_some()
            && entry.withdrawn.is_none()
            && !targets.contains(&entry.number)
            && !plan
                .delete
                .is_disjoint(&all_paths(&stored_manifest(store, &entry.commit).await?)?)
        {
            plan.expired.push(entry.number.clone());
        }
    }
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
        let manifest = stored_manifest(store, id).await?;
        if let Some(deleted) = manifest.get(DELETED).and_then(Value::as_array) {
            // An interrupted run got this far: record the same files again.
            let deleted = deleted.iter().filter_map(Value::as_str);
            if deleted.clone().any(|p| plan.delete.contains(p)) {
                added.extend(deleted.map(str::to_owned));
            }
            continue;
        }
        let paths = all_paths(&manifest)?;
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

/// Delete the metadata of a commit.
pub async fn delete_catalog(store: &Store, id: &str) -> Result<()> {
    store.delete_dir(&catalog_dir(id)).await?;
    // Name the responses: `tables` is an object and also the prefix of others,
    // and some stores leave such objects out of a listing.
    let manifest = stored_manifest(store, id).await?;
    for key in crate::rest::keys(store, id, &manifest::tables(&manifest)?)? {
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

/// Refuse to bring back what was withdrawn from a host. While a withdrawal is
/// unfinished, nothing says which files it deletes, so everything is refused.
pub async fn check(store: &Store, manifest: &Map<String, Value>) -> Result<()> {
    let Some(list) = releases::current(store).await? else {
        return Ok(());
    };
    let list = crate::versions::parse_list(&list.bytes)?;
    let versions = Listed::read(&list)?;
    check_expired(&versions, manifest.get("fdl:commit"))?;
    let wanted = all_paths(manifest)?;
    for version in versions {
        let Some(reason) = &version.withdrawn else {
            continue;
        };
        let record = stored_manifest(store, &version.commit).await?;
        ensure!(
            record.contains_key(WITHDRAWN),
            "withdrawing version {} did not finish: run `fdl withdraw {} --yes -m <reason>` again",
            version.number,
            version.number
        );
        for path in record
            .get(DELETED)
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
        {
            if path.as_str().is_some_and(|p| wanted.contains(p)) {
                bail!(
                    "{path} was withdrawn from this host with version {}: {reason}",
                    version.number
                );
            }
        }
    }
    Ok(())
}
