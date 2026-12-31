//! The version list of a host.

use crate::diff::Level;
use crate::host::Host;
use crate::manifest::{
    EXPIRED, EXPIRING, Published, WITHDRAWN, legacy_manifest_name, manifest_name,
};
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
    /// Legacy read-only withdrawal marker, if present.
    pub withdrawn: Option<String>,
    /// When the version was expired, if it was.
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

    pub fn is_active(&self) -> bool {
        self.expired.is_none() && self.withdrawn.is_none()
    }

    /// The latest active version (excluding expired and withdrawn entries).
    pub fn latest(versions: &[Self]) -> Result<&Self> {
        let latest = versions
            .iter()
            .filter(|v| v.is_active())
            .max_by_key(|v| &v.number);
        latest.context("no version is published")
    }

    /// A version by its number or commit ID, or `latest`.
    /// Readers treat expired and withdrawn entries as unreadable versions.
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
        if let Some(time) = &version.expired {
            bail!("version {} was expired at {time}", version.number);
        }
        Ok(version)
    }

    /// An expired or withdrawn version cannot be read or built on.
    pub fn has_data(&self) -> Result<()> {
        if let Some(reason) = &self.withdrawn {
            bail!("version {} was withdrawn: {reason}", self.number);
        }
        if let Some(time) = &self.expired {
            bail!("the data of version {} was deleted at {time}", self.number);
        }
        Ok(())
    }

    pub async fn manifest(&self, host: &Host) -> Result<crate::manifest::Snapshot> {
        let path = &self.path;
        let object = host.store.read(path).await?;
        let object = object.with_context(|| format!("missing published manifest {path}"))?;
        crate::local::remote(host, self.verified(&object.bytes)?).await
    }

    /// Read the manifest if it is the one that was published.
    pub fn verified(&self, bytes: &[u8]) -> Result<Map<String, Value>> {
        let path = &self.path;
        let hash = format!("sha256:{}", hex::encode(Sha256::digest(bytes)));
        if Some(hash) != self.hash {
            bail!("{path} differs from what was published (SHA-256 mismatch)");
        }
        let m =
            crate::manifest::parse_manifest(bytes).with_context(|| format!("invalid {path}"))?;
        anyhow::ensure!(
            m.get("fdl:commit").and_then(Value::as_str) == Some(&self.commit),
            "commit mismatch in {path}"
        );
        Ok(m)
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

/// The commit with the highest active version number in a list.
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

/// Read a commit manifest at an exact host path and normalize legacy manifests.
pub async fn stored_manifest_at(store: &Store, path: &str) -> Result<Option<Map<String, Value>>> {
    store
        .read(path)
        .await?
        .map(|o| {
            crate::manifest::parse_manifest(&o.bytes).with_context(|| format!("invalid {path}"))
        })
        .transpose()
}

/// Keep the original path and bytes when an older CLI already pushed this commit.
pub async fn stored_object(store: &Store, id: &str) -> Result<Option<(String, Object)>> {
    for path in [manifest_name(id), legacy_manifest_name(id)] {
        if let Some(object) = store.read(&path).await? {
            return Ok(Some((path, object)));
        }
    }
    Ok(None)
}

pub async fn stored_manifest_opt(store: &Store, id: &str) -> Result<Option<Map<String, Value>>> {
    stored_object(store, id)
        .await?
        .map(|(path, object)| {
            crate::manifest::parse_manifest(&object.bytes)
                .with_context(|| format!("invalid {path}"))
        })
        .transpose()
}

pub async fn stored_manifest(store: &Store, id: &str) -> Result<Map<String, Value>> {
    stored_manifest_opt(store, id)
        .await?
        .with_context(|| format!("missing manifest of commit {id}"))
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
pub fn next(versions: &[Listed]) -> Vec<Version> {
    match versions.iter().map(|v| &v.number).max() {
        Some(highest) => [Level::Patch, Level::Minor, Level::Major]
            .map(|level| bump(highest, level))
            .into(),
        None => vec![FIRST],
    }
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
    fn the_next_version_goes_on_from_the_highest_number() -> Result<()> {
        let entry = |number: &str| json!({"fdl:version": number, "fdl:commit": number, "path": "p", "hash": "h"});
        let list = json!({"resources": [entry("1.9.3"), entry("1.10.1"), entry("1.2.0")]});
        let numbers = next(&Listed::read(&list)?);
        assert_eq!(
            numbers.iter().map(Version::to_string).collect::<Vec<_>>(),
            ["1.10.2", "1.11.0", "2.0.0"]
        );
        assert_eq!(next(&[]), [FIRST]);
        Ok(())
    }

    #[test]
    fn versions_are_found_by_number_and_commit() -> Result<()> {
        let entry = |number: &str, commit: &str| json!({"fdl:version": number, "fdl:commit": commit, "path": "p", "hash": "h"});
        let list = json!({"resources": [
            entry("1.9.0", "a"),
            entry("1.10.0", "b"),
            entry("1.2.0", "c"),
            {"fdl:version": "2.0.0", "fdl:commit": "d", "path": "p", "fdl:withdrawn": "bad"},
            {"fdl:version": "2.1.0", "fdl:commit": "e", "path": "p", "fdl:expired": "2026-12-29T00:00:00Z"}
        ]});
        let versions = Listed::read(&list)?;
        for (name, commit) in [("latest", "b"), ("1.9.0", "a"), ("c", "c")] {
            assert_eq!(Listed::find(&versions, name)?.commit, commit, "{name}");
        }
        assert!(Listed::find(&versions, "1.9").is_err());
        assert!(Listed::find(&versions, "2.0.0").is_err());
        assert!(Listed::find(&versions, "2.1.0").is_err());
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
