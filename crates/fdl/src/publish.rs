//! `fdl publish`: give a pushed commit a version and list it in the version list.

use crate::diff::{Change, Level, compare, level};
use crate::disk;
use crate::host::Host;
use crate::manifest::{self, BASE, RESTORED, WITHDRAWN, catalog_dir, manifest_name};
use crate::project::{Project, SOURCE};
use crate::push::missing;
use crate::releases::{self, sync_latest};
use crate::versions::{FIRST, Listed, bump, parse_list, retry_conflicts, version_list, write_list};
use anyhow::{Context, Result, bail};
use semver::Version;
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};

/// Publish commit `id` on `host`. `at_least` raises the level chosen from the
/// changes since the latest version; it cannot lower it.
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
    if serde_json::from_slice::<Value>(&remote.bytes)?
        .get(WITHDRAWN)
        .is_some()
    {
        bail!("commit {id} was withdrawn from host {}", host.name);
    }
    let hash = disk::sha256_file(&project.commit_dir(id).join(SOURCE))?;
    if hash != hex::encode(Sha256::digest(&remote.bytes)) {
        bail!(
            "commit {id} on host {} differs from the local commit (SHA-256 mismatch)",
            host.name
        );
    }
    let manifest: Map<String, Value> = serde_json::from_slice(&remote.bytes)?;
    crate::withdraw::check(&host.store, &manifest).await?;
    let version = retry_conflicts(|| publish_once(host, id, &manifest, &hash, at_least)).await?;
    releases::append(host).await?;
    sync_latest(host).await?;
    Ok(version)
}

/// What changed between two versions of a host. A commit ID that is not
/// published names a local commit.
pub async fn diff(project: &Project, host: &Host, from: &str, to: &str) -> Result<Vec<Change>> {
    let versions = version_list(host).await?;
    let read = async |name: &str| match Listed::find(&versions, name) {
        Ok(version) => version.manifest(host).await,
        Err(_) if uuid::Uuid::parse_str(name).is_ok() => project.commit_manifest(name),
        Err(e) => Err(e),
    };
    compare(&read(from).await?, &read(to).await?)
}

async fn publish_once(
    host: &Host,
    id: &str,
    manifest: &Map<String, Value>,
    hash: &str,
    at_least: Option<Level>,
) -> Result<Option<Version>> {
    let store = &host.store;
    let current = releases::current(store).await?;
    let mut list: Value = match &current {
        Some(object) => parse_list(&object.bytes)?,
        None => json!({
            "name":manifest.get("name").cloned().unwrap_or(json!("dataset")),
            "profile":"data-package-catalog",
            "resources":[],
        }),
    };
    let path = manifest_name(id);
    let versions = Listed::read(&list)?;
    // Files can only be deleted after the list changed, so what is there now
    // stays if this list is replaced.
    crate::versions::check_expired(&versions, manifest.get("fdl:commit"))?;
    let missing = missing(host, id, manifest).await?;
    if !missing.is_empty() {
        let shown = missing.iter().take(10).cloned().collect::<Vec<_>>();
        bail!(
            "{} files of commit {id} are missing or incomplete on host {}: run `fdl push {id}` again\n  {}",
            missing.len(),
            host.name,
            shown.join("\n  ")
        );
    }
    if let Some(published) = versions.iter().find(|v| v.path == path) {
        return Ok(Some(published.number.clone()));
    }
    let version = if versions.is_empty() {
        FIRST
    } else {
        let latest = Listed::latest(&versions)?;
        // One part of the commit is that of its base. Publishing it would undo
        // what came after.
        if manifest
            .get(BASE)
            .is_some_and(|base| *base != latest.commit)
        {
            bail!(
                "commit {id} was not made from version {}, the latest one of host {}: make the commit again from that host",
                latest.number,
                host.name
            );
        }
        let changes = compare(&latest.manifest(host).await?, manifest)?;
        let level = level(&changes).max(at_least.unwrap_or(Level::Patch));
        bump(&latest.number, level)
    };
    let entries = list["resources"].as_array_mut().unwrap();
    let mut entry = json!({
        "name": version.to_string(),
        "profile": "data-package",
        "format": "json",
        "path": path,
        "hash": format!("sha256:{hash}"),
        "fdl:version": version.to_string(),
        "fdl:commit": id,
        "fdl:catalog": catalog_dir(id),
        "fdl:published": manifest::now_rfc3339(),
    });
    // Copied so that readers can show the history from the list alone.
    for key in ["created", "fdl:author", "fdl:message", RESTORED] {
        if let Some(value) = manifest.get(key) {
            entry[key] = value.clone();
        }
    }
    entries.push(entry);
    let written = write_list(store, current, &list).await?;
    Ok(written.then_some(version))
}
