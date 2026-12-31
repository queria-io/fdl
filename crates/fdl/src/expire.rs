//! `fdl expire`: delete all host files and commit manifests of retired versions.

use crate::host::Host;
use crate::manifest::{self, EXPIRED, EXPIRING, all_paths, catalog_dir};
use crate::releases::{self, Recorded};
use crate::store::Store;
use crate::versions::{Listed, read_list, retry_conflicts, stored_manifest_at, write_list};
use anyhow::{Context, Result, bail, ensure};
use futures::{StreamExt, TryStreamExt};
use semver::Version;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::collections::BTreeSet;

#[derive(Default)]
pub struct Plan {
    /// Versions, their commit IDs, and their manifest paths.
    pub versions: Vec<(Version, String, String)>,
    pub delete: BTreeSet<String>,
    /// How many files of these versions others still read.
    pub kept: usize,
    /// A durable checkpoint per target. No file inventory survives the operation.
    checkpoints: Vec<(String, Vec<u8>)>,
}

/// Delete the Iceberg and static REST catalog files of a commit.
async fn delete_catalog(store: &Store, id: &str, manifest_path: &str) -> Result<()> {
    store.delete_dir(&catalog_dir(id)).await?;
    // Name the REST responses explicitly: objects such as `namespaces` and
    // `namespaces/<ns>/tables` are also prefixes of child keys, and some S3
    // stores (including MinIO) omit them from recursive directory listings.
    if matches!(store, Store::S3(_))
        && let Some(manifest) = stored_manifest_at(store, manifest_path).await?
    {
        for key in crate::rest::keys(store, id, &manifest::tables(&manifest)?)? {
            store.delete(&key).await?;
        }
    }
    for dir in [format!("rest/{id}/"), format!("rest/v1/{id}/")] {
        store.delete_dir(&dir).await?;
    }
    Ok(())
}

/// Work out the plan, and carry it out if `delete` is set. Another run may
/// still be deleting the files of versions that are marked, and nothing tells
/// whether it is alive, so finishing them takes `resume`.
pub async fn expire(host: &Host, targets: &[Version], delete: bool, resume: bool) -> Result<Plan> {
    let run = expire_locked(host, targets, delete, resume);
    if delete {
        host.store.exclusive(run).await
    } else {
        run.await
    }
}

async fn expire_locked(
    host: &Host,
    targets: &[Version],
    delete: bool,
    resume: bool,
) -> Result<Plan> {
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
        // Alpha indexes omit the dataset ID. Only trust the manifest
        // matching the latest live release's path, commit and SHA-256.
        let latest;
        let dataset = if let Some(id) = list.get("id") {
            id.as_str().context("invalid dataset ID")?
        } else {
            let version = Listed::latest(&versions)?;
            ensure!(
                version.path == manifest::manifest_name(&version.commit)
                    || version.path == manifest::legacy_manifest_name(&version.commit),
                "unsupported manifest path: {}", version.path
            );
            manifest::commit_ms(&version.commit)?;
            let object = store.read(&version.path).await?.context("missing latest manifest")?;
            latest = version.verified(&object.bytes)?;
            manifest::dataset_id(&latest).context("missing dataset ID")?
        };
        let plan = plan(host, dataset, &versions, targets).await?;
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
                // Keep the hash until cleanup completes, so resume can
                // verify the descriptor if the release record was missing.
                entry.as_object_mut().context("invalid release")?.shift_remove("fdl:catalog");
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
    // Only after this barrier may catalog deletion start. A retry before
    // it can rediscover the full set in Iceberg even if some shared objects
    // have already gone. A retry after it needs no partial catalog.
    for (key, bytes) in &plan.checkpoints {
        if !store.create(key, bytes.clone()).await? {
            ensure!(
                store.read(key).await?.is_some_and(|o| o.bytes == *bytes),
                "conflicting expiration checkpoint {key}"
            );
        }
    }
    for (_, id, path) in &plan.versions {
        delete_catalog(store, id, path).await?;
    }
    // Delete commit manifests last so an interrupted run can resume safely.
    for (_, _, path) in &plan.versions {
        store.delete(path).await?;
    }
    let done = &plan.versions;
    retry_conflicts(|| async move {
        let (current, mut list) = read_list(host).await?;
        for version in Listed::read(&list)? {
            if let Some((_, id, path)) =
                done.iter().find(|(number, _, _)| *number == version.number)
            {
                ensure!(
                    version.commit == *id && version.path == *path && version.expired.is_some(),
                    "changed version during expiration: {}",
                    version.number
                );
                let entry = list["resources"][version.position]
                    .as_object_mut()
                    .context("invalid release")?;
                entry.shift_remove(EXPIRING);
                entry.shift_remove("hash");
            }
        }
        let written = write_list(store, Some(current), &list).await?;
        Ok(written.then_some(()))
    })
    .await?;
    Ok(plan)
}

async fn plan(
    host: &Host,
    dataset: &str,
    versions: &[Listed],
    targets: &[Version],
) -> Result<Plan> {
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
    let mut known_commits = BTreeSet::new();
    let mut numbers = BTreeSet::new();
    let mut commits = Vec::new();
    for version in versions {
        let id = version.commit.as_str();
        manifest::commit_ms(id)?;
        ensure!(
            known_commits.insert(id) && numbers.insert(&version.number),
            "duplicate version or commit in catalog"
        );
        ensure!(
            (version.path == manifest::manifest_name(id)
                || version.path == manifest::legacy_manifest_name(id))
                && version.withdrawn.is_none(),
            "unsupported manifest path or withdrawn version: {}",
            version.path
        );
        ensure!(
            !version.expiring || version.expired.is_some(),
            "invalid expiration state"
        );
        let target = targets.contains(&version.number) || version.expiring;
        if target && version.number == *latest {
            bail!("version {latest} is the latest: its data stays");
        }
        // A damaged list must not hide the references of a live version.
        // Even a completed expiration must have a durable checkpoint.
        if target && (version.expired.is_none() || version.expiring) {
            plan.versions
                .push((version.number.clone(), id.to_owned(), version.path.clone()));
        }
        commits.push((id.to_owned(), version.path.clone(), Some(version), target));
    }
    if plan.versions.is_empty() {
        return Ok(plan);
    }
    // Commits without a version may be waiting for their publication.
    for (dir, prefix) in [("", "datapackage-"), ("commits/", "")] {
        for name in store.list(dir).await? {
            if let Some(id) = name
                .strip_prefix(prefix)
                .and_then(|n| n.strip_suffix(".json"))
            {
                manifest::commit_ms(id)?;
                let path = format!("{dir}{name}");
                if known_commits.contains(id) {
                    ensure!(
                        versions.iter().any(|v| v.path == path),
                        "ambiguous descriptor for {id}"
                    );
                } else {
                    commits.push((id.to_owned(), path, None, false));
                }
            }
        }
    }
    let read = commits
        .into_iter()
        .map(async |(id, path, version, target)| {
            let marker = format!("expiration/{id}.json");
            if target {
                check_local_path(store, &marker)?;
                check_local_path(store, &format!("catalog/{id}"))?;
                check_local_path(store, &format!("rest/{id}"))?;
                check_local_path(store, &format!("rest/v1/{id}"))?;
            }
            let done = store.read(&marker).await?;
            let object = store.read(&path).await?;
            if let Some(done) = done {
                let checkpoint: Value = serde_json::from_slice(&done.bytes)?;
                ensure!(
                    version.is_some_and(|v| v.expired.is_some())
                        && checkpoint["commit"] == id
                        && checkpoint["version"].as_str()
                            == version.map(|v| v.number.to_string()).as_deref()
                        && checkpoint["hash"].is_string(),
                    "invalid checkpoint {marker}"
                );
                if let Some(o) = object {
                    ensure!(
                        checkpoint["hash"] == hash(&o.bytes),
                        "changed descriptor {path}"
                    );
                }
                return anyhow::Ok((target, BTreeSet::new(), None));
            }
            // Older writers finalized expired versions without a checkpoint.
            // A missing descriptor is safe only after a recorded expiration.
            if let Some(v) = version.filter(|v| v.expired.is_some() && !v.expiring) {
                ensure!(
                    object.is_none()
                        && store
                            .read(&format!("releases/{}.expired.json", v.number))
                            .await?
                            .is_some(),
                    "missing expiration checkpoint {marker}"
                );
                return Ok((target, BTreeSet::new(), None));
            }
            let object = object.with_context(|| format!("missing manifest {path}"))?;
            let digest = hash(&object.bytes);
            if let Some(v) = version {
                // Repair can reconstruct a partially expired entry without its
                // original hash. The immutable release still has that hash.
                let release = format!("releases/{}.json", v.number);
                if let Some(record) = store.read(&release).await? {
                    let record: Value = serde_json::from_slice(&record.bytes)?;
                    ensure!(
                        record["fdl:commit"] == id
                            && record["path"] == path
                            && record["hash"] == digest,
                        "descriptor disagrees with {release}"
                    );
                } else {
                    ensure!(v.hash.is_some(), "missing {release} and descriptor hash");
                }
                ensure!(
                    (v.expiring && v.hash.is_none()) || v.hash.as_ref() == Some(&digest),
                    "invalid hash of {path}"
                );
            }
            let descriptor = manifest::parse_manifest(&object.bytes)?;
            ensure!(
                descriptor.get("fdl:commit") == Some(&json!(id))
                    && manifest::dataset_id(&descriptor) == Some(dataset)
                    && !descriptor.contains_key(manifest::WITHDRAWN),
                "wrong dataset or commit in {path}"
            );
            let snapshot = crate::local::remote(host, descriptor).await?;
            let paths = all_paths(&snapshot)?;
            for key in &paths {
                check_shared(store, key)?;
            }
            let checkpoint = if let Some(v) = version.filter(|_| target) {
                let record = json!({"commit":id, "version":v.number.to_string(), "hash":digest});
                Some((marker, serde_json::to_vec(&record)?))
            } else {
                None
            };
            Ok((target, paths, checkpoint))
        });
    let mut read = futures::stream::iter(read).buffered(8);
    let mut old = BTreeSet::new();
    let mut needed = BTreeSet::new();
    while let Some((target, paths, checkpoint)) = read.try_next().await? {
        if target {
            old.extend(paths);
            plan.checkpoints.extend(checkpoint);
        } else {
            needed.extend(paths);
        }
    }
    plan.kept = old.intersection(&needed).count();
    plan.delete = old.difference(&needed).cloned().collect();
    Ok(plan)
}

fn hash(bytes: &[u8]) -> String {
    format!("sha256:{}", hex::encode(Sha256::digest(bytes)))
}

/// Table data may use a custom DuckLake directory, never a control prefix.
fn check_shared(store: &Store, key: &str) -> Result<()> {
    crate::store::check_key(key)?;
    let (dir, file) = key.split_once('/').unwrap_or(("", key));
    let valid = match dir.to_ascii_lowercase().as_str() {
        "assets" => crate::checksum::named(key).is_some(),
        "profiles" => file
            .strip_suffix(".json")
            .is_some_and(|s| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit())),
        "commits" => file
            .strip_suffix(".db")
            .is_some_and(|s| manifest::commit_ms(s).is_ok()),
        "catalog" | "rest" | "releases" | "expiration" | "versions" => false,
        _ => key.to_ascii_lowercase().ends_with(".parquet"),
    };
    ensure!(valid, "unsupported file reference {key}");
    check_local_path(store, key)
}

fn check_local_path(store: &Store, key: &str) -> Result<()> {
    if let Store::Local(root) = store {
        let mut path = root.clone();
        for component in key.split('/') {
            path.push(component);
            match path.symlink_metadata() {
                Ok(m) => ensure!(!m.is_symlink(), "symlink in shared file path {key}"),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => break,
                Err(e) => return Err(e.into()),
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shared_paths_exclude_control_files_and_links() -> Result<()> {
        let tmp = tempfile::tempdir()?;
        let store = Store::Local(tmp.path().to_owned());
        for key in [
            "datapackage.json",
            "commits/HEAD",
            "rest/v1/config",
            "catalog/a.parquet",
            "releases/1.0.0.json",
            "expiration/record.json",
            "../x.parquet",
            "a/../x.parquet",
            "assets/arbitrary",
            "profiles/arbitrary.json",
            ".fdl-publish.lock",
        ] {
            assert!(check_shared(&store, key).is_err(), "{key}");
        }
        check_shared(&store, "tables/main.t/data.parquet")?;
        check_shared(&store, "custom/data.parquet")?;
        check_shared(&store, &format!("commits/{}.db", uuid::Uuid::now_v7()))?;
        check_shared(&store, &format!("assets/{}", "0".repeat(64)))?;
        check_shared(&store, &format!("profiles/{}.json", "0".repeat(64)))?;
        #[cfg(unix)]
        {
            std::os::unix::fs::symlink(tmp.path(), tmp.path().join("link"))?;
            assert!(check_shared(&store, "link/outside.parquet").is_err());
        }
        Ok(())
    }
}
