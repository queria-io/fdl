//! The version list of a host.

use crate::diff::Level;
use crate::host::Host;
use crate::manifest::{EXPIRED, EXPIRING, Published, WITHDRAWN, manifest_name};
use crate::project::SOURCE;
use crate::store::{Object, Store};
use anyhow::{Context, Result, bail};
use semver::Version;
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};

const MAX_RETRIES: usize = 5;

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
            Ok(Self {
                position,
                number: Version::parse(&text("fdl:version")?).context("invalid fdl:version")?,
                commit: text("fdl:commit")?,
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

    /// A version by its number or commit ID, or `latest`.
    pub fn find<'a>(versions: &'a [Self], name: &str) -> Result<&'a Self> {
        if name == "latest" {
            return Self::latest(versions);
        }
        let named = |v: &&Self| v.number.to_string() == name || v.commit == name;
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

pub fn parse_list(bytes: &[u8]) -> Result<Value> {
    serde_json::from_slice(bytes).context("invalid version list: `fdl repair` makes it again")
}

pub async fn read_list(host: &Host) -> Result<(Object, Value)> {
    let current = host.store.read(SOURCE).await?;
    let current = current.with_context(|| format!("nothing is published on host {}", host.name))?;
    let list = parse_list(&current.bytes)?;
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

/// Replace the version list. False means that another writer was first.
pub async fn write_list(store: &Store, current: Option<Object>, list: &Value) -> Result<bool> {
    let mut bytes = serde_json::to_vec_pretty(list)?;
    bytes.push(b'\n');
    match current {
        None => store.create(SOURCE, bytes).await,
        Some(old) => store.replace(SOURCE, bytes, old.etag.as_deref()).await,
    }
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

pub async fn stored_manifest(store: &Store, id: &str) -> Result<Map<String, Value>> {
    let object = store
        .read(&manifest_name(id))
        .await?
        .with_context(|| format!("missing manifest of commit {id}"))?;
    serde_json::from_slice(&object.bytes).with_context(|| format!("invalid manifest of {id}"))
}

/// Refuse to write while files are being deleted, and to bring back an expired
/// version.
pub fn check_expired(versions: &[Listed], commit: Option<&Value>) -> Result<()> {
    if let Some(version) = versions.iter().find(|v| v.expiring) {
        bail!(
            "the data of version {0} is being deleted: try again later, or run `fdl expire {0} --resume --yes` if that was interrupted",
            version.number
        );
    }
    let same = |v: &&Listed| commit.is_some_and(|id| *id == v.commit);
    match versions.iter().find(same) {
        Some(version) => version.has_data(),
        None => Ok(()),
    }
}

pub const FIRST: Version = Version::new(1, 0, 0);

/// The numbers that the next version can get.
pub fn next(versions: &[Listed]) -> Result<Vec<Version>> {
    if versions.is_empty() {
        return Ok(vec![FIRST]);
    }
    let latest = &Listed::latest(versions)?.number;
    let levels = [Level::Patch, Level::Minor, Level::Major];
    Ok(levels.map(|level| bump(latest, level)).into())
}

pub fn bump(v: &Version, level: Level) -> Version {
    match level {
        Level::Major => Version::new(v.major + 1, 0, 0),
        Level::Minor => Version::new(v.major, v.minor + 1, 0),
        Level::Patch => Version::new(v.major, v.minor, v.patch + 1),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn versions_are_found_by_number_and_commit() -> Result<()> {
        let entry = |number: &str, commit: &str| json!({"fdl:version": number, "fdl:commit": commit, "path": "p", "hash": "h"});
        let list = json!({"resources": [
            entry("1.9.0", "a"), entry("1.10.0", "b"), entry("1.2.0", "c")
        ]});
        let versions = Listed::read(&list)?;
        for (name, commit) in [("latest", "b"), ("1.9.0", "a"), ("c", "c")] {
            assert_eq!(Listed::find(&versions, name)?.commit, commit, "{name}");
        }
        assert!(Listed::find(&versions, "1.9").is_err());
        assert_eq!(latest_commit(&list)?, "b");
        Ok(())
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
