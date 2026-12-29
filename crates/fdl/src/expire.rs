//! `fdl expire`: delete all host files and commit manifests of retired versions.

use crate::host::Host;
use crate::manifest::{self, EXPIRED, EXPIRING, all_paths, catalog_dir};
use crate::releases::{self, Recorded};
use crate::store::Store;
use crate::versions::{Listed, read_list, retry_conflicts, stored_manifest_opt, write_list};
use anyhow::{Result, bail, ensure};
use futures::{StreamExt, TryStreamExt};
use semver::Version;
use serde_json::json;
use std::collections::BTreeSet;

#[derive(Default)]
pub struct Plan {
    /// Versions, their commit IDs, and their manifest paths.
    pub versions: Vec<(Version, String, String)>,
    pub delete: BTreeSet<String>,
    /// How many files of these versions others still read.
    pub kept: usize,
}

/// Delete the Iceberg and static REST catalog files of a commit.
async fn delete_catalog(store: &Store, id: &str) -> Result<()> {
    for dir in [
        catalog_dir(id),
        format!("rest/{id}/"),
        format!("rest/v1/{id}/"),
    ] {
        store.delete_dir(&dir).await?;
    }
    Ok(())
}

/// Work out the plan, and carry it out if `delete` is set. Another run may
/// still be deleting the files of versions that are marked, and nothing tells
/// whether it is alive, so finishing them takes `resume`.
pub async fn expire(host: &Host, targets: &[Version], delete: bool, resume: bool) -> Result<Plan> {
    let _guard = host.store.lock().await?;
    let store = &host.store;
    let plan = retry_conflicts(|| async move {
        let recorded = Recorded::read(store).await?;
        let (current, mut list) = read_list(host).await?;
        let versions = Listed::read(&list)?;
        recorded.check(&versions)?;
        if let Some(version) = versions.iter().find(|v| v.expiring && !resume) {
            bail!(
                "the data of version {} is being deleted: wait, or add --resume if you are sure that no other `fdl expire` is running",
                version.number
            );
        }
        let plan = plan(host, &versions, targets).await?;
        if !delete || plan.versions.is_empty() {
            return Ok(Some(plan));
        }
        let now = manifest::now_rfc3339();
        let before = list.clone();
        for version in &versions {
            if plan
                .versions
                .iter()
                .any(|(n, _, _)| *n == version.number)
                && !version.expiring
            {
                let entry = &mut list["resources"][version.position];
                entry[EXPIRED] = json!(now);
                entry[EXPIRING] = json!(true);
                if let Some(entry) = entry.as_object_mut() {
                    entry.shift_remove("fdl:catalog");
                    entry.shift_remove("hash");
                }
            }
        }
        // From here on nobody can publish until the files are gone, so the
        // versions that the plan looked at are all there are.
        let done = list == before || write_list(store, Some(current), &list).await?;
        Ok(done.then_some(plan))
    })
    .await?;
    if !delete || plan.versions.is_empty() {
        return Ok(plan);
    }
    releases::record(host).await?;
    futures::stream::iter(&plan.delete)
        .map(|path| store.delete(path))
        .buffered(16)
        .try_collect::<()>()
        .await?;
    for (_, id, _) in &plan.versions {
        delete_catalog(store, id).await?;
    }
    // Delete commit manifests last so an interrupted run can resume safely.
    for (_, _, path) in &plan.versions {
        store.delete(path).await?;
    }
    let done = &plan.versions;
    retry_conflicts(|| async move {
        let (current, mut list) = read_list(host).await?;
        for version in Listed::read(&list)? {
            if done.iter().any(|(number, _, _)| *number == version.number) {
                let entry = list["resources"][version.position].as_object_mut();
                entry.and_then(|entry| entry.shift_remove(EXPIRING));
            }
        }
        let written = write_list(store, Some(current), &list).await?;
        Ok(written.then_some(()))
    })
    .await?;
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
    // They may read the same files, and nothing here says which.
    if !store.list("versions/").await?.is_empty() {
        bail!(
            "host {} also has versions of the Python CLI (versions/), which may read the same files",
            host.name
        );
    }
    let latest = &Listed::latest(versions)?.number;
    let mut plan = Plan::default();
    // Commits without a version may be waiting for their publication.
    let mut readers = BTreeSet::new();
    for name in store.list("").await? {
        if let Some(id) = name
            .strip_prefix("datapackage-")
            .and_then(|rest| rest.strip_suffix(".json"))
            && uuid::Uuid::parse_str(id).is_ok()
        {
            readers.insert(id.to_owned());
        }
    }
    for name in store.list("commits/").await? {
        if let Some(id) = name.strip_suffix(".json")
            && uuid::Uuid::parse_str(id).is_ok()
        {
            readers.insert(id.to_owned());
        }
    }
    for version in versions {
        // Versions that an interrupted run marked are finished with the others.
        let target = targets.contains(&version.number) || version.expiring;
        if target && version.number == *latest {
            bail!("version {latest} is the latest: its data stays");
        }
        if version.withdrawn.is_some() || (version.expired.is_some() && !version.expiring) {
            readers.remove(&version.commit);
        } else if target {
            readers.remove(&version.commit);
            plan.versions.push((
                version.number.clone(),
                version.commit.clone(),
                version.path.clone(),
            ));
        }
    }
    let read = async |ids: Vec<&String>| -> Result<BTreeSet<String>> {
        let read = ids.into_iter().map(async |id| {
            let Some(manifest) = stored_manifest_opt(store, id).await? else {
                // An interrupted expire may have already deleted the manifest.
                return Ok(BTreeSet::new());
            };
            if manifest.contains_key(manifest::WITHDRAWN) {
                return Ok(BTreeSet::new());
            }
            all_paths(&manifest)
        });
        let read: Vec<_> = futures::stream::iter(read)
            .buffered(16)
            .try_collect()
            .await?;
        Ok(read.into_iter().flatten().collect())
    };
    if plan.versions.is_empty() {
        return Ok(plan);
    }
    let old = read(plan.versions.iter().map(|(_, id, _)| id).collect()).await?;
    let needed = read(readers.iter().collect()).await?;
    plan.kept = old.intersection(&needed).count();
    plan.delete = old.difference(&needed).cloned().collect();
    Ok(plan)
}
