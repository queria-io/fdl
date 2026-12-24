//! `fdl publish`: give a pushed commit a version and list it in the version list.

use crate::diff::{Change, Level, compare, level};
use crate::expire::{EXPIRED, EXPIRING};
use crate::package::{self, BASE, Project, Published, SOURCE};
use crate::push::{Host, catalog_dir, manifest_name, missing};
use crate::restore::RESTORED;
use crate::store::{Object, Store};
use crate::withdraw::WITHDRAWN;
use anyhow::{Context, Result, bail};
use semver::Version;
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};

const MAX_RETRIES: usize = 5;
const TAGS: &str = "fdl:tags";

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
    let hash = package::sha256_file(&project.commit_dir(id).join(SOURCE))?;
    if hash != hex::encode(Sha256::digest(&remote.bytes)) {
        bail!(
            "commit {id} on host {} differs from the local commit (SHA-256 mismatch)",
            host.name
        );
    }
    let manifest: Map<String, Value> = serde_json::from_slice(&remote.bytes)?;
    crate::withdraw::check(&host.store, &manifest).await?;
    let version = retry_conflicts(|| publish_once(host, id, &manifest, &hash, at_least)).await?;
    sync_latest(host).await?;
    Ok(version)
}

/// Send readers of the REST catalog to the latest version of the list.
async fn sync_latest(host: &Host) -> Result<()> {
    retry_conflicts(|| async {
        Ok(crate::rest::sync_latest(&host.store, &host.url)
            .await?
            .then_some(()))
    })
    .await
    .context("version list updated but catalog update failed; run the command again")
}

/// Give the version `name` a tag. A tag always means the same version.
pub async fn tag(host: &Host, tag: &str, name: &str) -> Result<Version> {
    check_tag(tag)?;
    let _guard = host.store.lock().await?;
    retry_conflicts(|| async move {
        let (current, mut list) = read_list(host).await?;
        let versions = Listed::read(&list)?;
        let version = Listed::find(&versions, name)?;
        match versions.iter().find(|v| v.tags.iter().any(|t| t == tag)) {
            Some(tagged) if tagged.number == version.number => {
                return Ok(Some(version.number.clone()));
            }
            Some(tagged) => bail!(
                "{tag} already names version {}, and a tag does not move",
                tagged.number
            ),
            None => {}
        }
        let mut tags = version.tags.clone();
        tags.push(tag.to_owned());
        list["resources"][version.position][TAGS] = json!(tags);
        let written = write_list(&host.store, Some(current), &list).await?;
        Ok(written.then(|| version.number.clone()))
    })
    .await
}

/// Tags must differ from every other way to name a version: numbers, ranges
/// such as `1.2`, commit IDs and `latest`.
fn check_tag(tag: &str) -> Result<()> {
    let first = tag.starts_with(|c: char| c.is_ascii_lowercase() || c.is_ascii_digit());
    let rest = |c: char| c.is_ascii_lowercase() || c.is_ascii_digit() || "._-".contains(c);
    if !first || tag.len() > 128 || !tag.chars().all(rest) {
        bail!("invalid tag {tag:?}: use up to 128 lowercase letters, digits, '.', '_' and '-'");
    }
    let number = tag.strip_prefix('v').unwrap_or(tag);
    if tag == "latest"
        || semver::VersionReq::parse(number).is_ok()
        || uuid::Uuid::parse_str(tag).is_ok()
    {
        bail!("invalid tag {tag:?}: it reads as a version");
    }
    Ok(())
}

/// A version in the list of a host.
pub struct Listed {
    pub position: usize,
    pub number: Version,
    pub commit: String,
    /// Why the files were deleted, if they were.
    pub withdrawn: Option<String>,
    /// When the data was deleted for its age, if it was.
    pub expired: Option<String>,
    pub expiring: bool,
    tags: Vec<String>,
    pub path: String,
    pub hash: Option<String>,
}

impl Listed {
    pub fn read(list: &Value) -> Result<Vec<Self>> {
        let entries = list["resources"]
            .as_array()
            .context("version list has no resources")?;
        let read = |(position, entry): (usize, &Value)| {
            let text = |key: &str| {
                let value = entry[key].as_str().map(str::to_owned);
                value.with_context(|| format!("version {position} of the list has no {key}"))
            };
            let tags = entry[TAGS].as_array().into_iter().flatten();
            Ok(Self {
                position,
                number: Version::parse(&text("fdl:version")?).context("invalid fdl:version")?,
                commit: text("fdl:commit")?,
                tags: tags.filter_map(Value::as_str).map(str::to_owned).collect(),
                path: text("path")?,
                hash: entry["hash"].as_str().map(str::to_owned),
                withdrawn: entry[WITHDRAWN].as_str().map(str::to_owned),
                expired: entry[EXPIRED].as_str().map(str::to_owned),
                expiring: entry[EXPIRING] == true,
            })
        };
        entries.iter().enumerate().map(read).collect()
    }

    /// The latest version is the one with the highest number.
    pub fn latest(versions: &[Self]) -> Result<&Self> {
        let latest = versions.iter().max_by_key(|v| &v.number);
        latest.context("no version is published")
    }

    /// A version by its number, tag or commit ID, or `latest`.
    pub fn find<'a>(versions: &'a [Self], name: &str) -> Result<&'a Self> {
        if name == "latest" {
            return Self::latest(versions);
        }
        let named = |v: &&Self| {
            v.number.to_string() == name || v.commit == name || v.tags.iter().any(|t| t == name)
        };
        let version = versions.iter().find(named);
        let version = version.with_context(|| format!("no version {name}"))?;
        if let Some(reason) = &version.withdrawn {
            bail!("version {} was withdrawn: {reason}", version.number);
        }
        Ok(version)
    }

    /// An expired version can be described, but not read or built on.
    pub fn has_data(&self) -> Result<()> {
        if let Some(time) = &self.expired {
            bail!("the data of version {} was deleted at {time}", self.number);
        }
        Ok(())
    }

    pub async fn manifest(&self, host: &Host) -> Result<Map<String, Value>> {
        let path = &self.path;
        let object = host.store.read(path).await?;
        let object = object.with_context(|| format!("missing published manifest {path}"))?;
        self.verified(&object.bytes)
    }

    /// Read the manifest if it is the one that was published.
    pub fn verified(&self, bytes: &[u8]) -> Result<Map<String, Value>> {
        let path = &self.path;
        let hash = format!("sha256:{}", hex::encode(Sha256::digest(bytes)));
        if Some(hash) != self.hash {
            bail!("{path} differs from what was published (SHA-256 mismatch)");
        }
        serde_json::from_slice(bytes).with_context(|| format!("invalid {path}"))
    }
}

pub async fn read_list(host: &Host) -> Result<(Object, Value)> {
    let current = host.store.read(SOURCE).await?;
    let current = current.with_context(|| format!("nothing is published on host {}", host.name))?;
    let list = serde_json::from_slice(&current.bytes).context("invalid version list")?;
    Ok((current, list))
}

pub async fn version_list(host: &Host) -> Result<Vec<Listed>> {
    Listed::read(&read_list(host).await?.1)
}

/// The latest version, or None if nothing is published.
pub async fn latest(host: &Host) -> Result<Option<Published>> {
    if host.store.read(SOURCE).await?.is_none() {
        return Ok(None);
    }
    let versions = version_list(host).await?;
    let latest = Listed::latest(&versions)?;
    Ok(Some((latest.commit.clone(), latest.manifest(host).await?)))
}

/// The commit with the highest version number in a list.
pub fn latest_commit(list: &Value) -> Result<String> {
    Ok(Listed::latest(&Listed::read(list)?)?.commit.clone())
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

/// Replace the version list, keeping the old bytes under `history/`. False
/// means that another writer was first.
pub async fn write_list(store: &Store, current: Option<Object>, list: &Value) -> Result<bool> {
    let mut bytes = serde_json::to_vec_pretty(list)?;
    bytes.push(b'\n');
    let Some(old) = current else {
        return store.create(SOURCE, bytes).await;
    };
    let time = chrono::Utc::now().format("%Y%m%dT%H%M%S%.9fZ");
    let backup = format!("history/{time}.json");
    Ok(store.create(&backup, old.bytes).await?
        && store.replace(SOURCE, bytes, old.etag.as_deref()).await?)
}

// Only a failed write precondition warrants rebuilding the version list.
// Propagate transport errors and unsupported conditional writes immediately.
pub async fn retry_conflicts<T, F, Fut>(mut attempt: F) -> Result<T>
where
    F: FnMut() -> Fut,
    Fut: Future<Output = Result<Option<T>>>,
{
    for _ in 0..=MAX_RETRIES {
        if let Some(done) = attempt().await? {
            return Ok(done);
        }
    }
    bail!("conditional write conflict after {MAX_RETRIES} retries")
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
    let versions = Listed::read(&list)?;
    // Files can only be deleted after the list changed, so what is there now
    // stays if this list is replaced.
    crate::expire::check(&versions, manifest.get("fdl:commit"))?;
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
        Version::new(1, 0, 0)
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
        "fdl:published": package::now_rfc3339(),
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

fn bump(v: &Version, level: Level) -> Version {
    match level {
        Level::Major => Version::new(v.major + 1, 0, 0),
        Level::Minor => Version::new(v.major, v.minor + 1, 0),
        Level::Patch => Version::new(v.major, v.minor, v.patch + 1),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn versions_are_found_by_number_tag_and_commit() -> Result<()> {
        let entry = |number: &str, commit: &str| json!({"fdl:version": number, "fdl:commit": commit, "path": "p", "hash": "h"});
        let mut list = json!({"resources": [
            entry("1.9.0", "a"), entry("1.10.0", "b"), entry("1.2.0", "c")
        ]});
        list["resources"][0][TAGS] = json!(["fy2025"]);
        let versions = Listed::read(&list)?;
        for (name, commit) in [("latest", "b"), ("1.9.0", "a"), ("fy2025", "a"), ("c", "c")] {
            assert_eq!(Listed::find(&versions, name)?.commit, commit, "{name}");
        }
        assert!(Listed::find(&versions, "1.9").is_err());
        assert_eq!(latest_commit(&list)?, "b");
        Ok(())
    }

    #[test]
    fn tags_do_not_read_as_versions() {
        for tag in ["fy2025", "2025-census", "stable", "v2-beta"] {
            assert!(check_tag(tag).is_ok(), "{tag}");
        }
        let id = "01941d2c-7e2a-7000-8000-000000000000";
        for tag in [
            "", "latest", "1.0.0", "1.2", "2025", "v1", "x", "A", "-a", "a/b", id,
        ] {
            assert!(check_tag(tag).is_err(), "{tag}");
        }
    }

    #[tokio::test(flavor = "current_thread")]
    async fn retries_only_precondition_conflicts() {
        let mut attempts = 0;
        let result: Result<()> = retry_conflicts(|| {
            attempts += 1;
            std::future::ready(Ok(None))
        })
        .await;
        assert!(result.is_err());
        assert_eq!(attempts, MAX_RETRIES + 1);

        let mut attempts = 0;
        let result: Result<()> = retry_conflicts(|| {
            attempts += 1;
            std::future::ready(Err(anyhow::anyhow!("conditional writes unsupported")))
        })
        .await;
        assert!(result.is_err());
        assert_eq!(attempts, 1);
    }
}
