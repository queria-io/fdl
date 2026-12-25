//! `fdl mirror`: copy a published version to a store of one's own.
//!
//! The version list goes last, so a reader of the copy never finds a version
//! that is not all there. Files never change, so a repeated run only copies
//! what is new.

use crate::fetch::KEPT;
use crate::package::{self, SOURCE};
use crate::profile::PROFILE;
use crate::publish::{Listed, parse_list, retry_conflicts, write_list};
use crate::push::{Host, absent, files, manifest_name, place, with_deletes};
use crate::store::{Store, check_key};
use crate::withdraw::{WITHDRAWN, paths};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Map, Value};
use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::Duration;
use tokio::time::Instant;

type Object = Map<String, Value>;

/// Tries for one file. A copy of many files meets a dropped connection or a
/// busy host now and then.
const ATTEMPTS: u32 = 5;

/// Where a dataset is served from, read no faster than its host allows.
struct Origin {
    url: String,
    client: reqwest::Client,
    gap: Duration,
    next: Option<Instant>,
}

impl Origin {
    fn new(url: &str, per_minute: u32) -> Result<Self> {
        ensure!(
            ["https://", "http://", "file://"]
                .iter()
                .any(|s| url.starts_with(s)),
            "the dataset URL must start with https://, http:// or file://"
        );
        ensure!(per_minute > 0, "--per-minute must be above 0");
        Ok(Self {
            url: format!("{}/", url.trim_end_matches('/')),
            client: reqwest::Client::builder()
                .user_agent(concat!("fdl/", env!("CARGO_PKG_VERSION")))
                .connect_timeout(Duration::from_secs(30))
                .read_timeout(Duration::from_secs(60))
                .build()?,
            gap: Duration::from_secs(60) / per_minute,
            next: None,
        })
    }

    async fn download(&mut self, key: &str, to: &Path) -> Result<()> {
        check_key(key)?;
        if let Some(dir) = self.url.strip_prefix("file://") {
            let from = PathBuf::from(dir).join(key);
            fs::copy(&from, to).with_context(|| format!("cannot copy {}", from.display()))?;
            return Ok(());
        }
        let url = format!("{}{}", self.url, encoded(key));
        for attempt in 1.. {
            if let Some(next) = self.next {
                tokio::time::sleep_until(next).await;
            }
            self.next = Some(Instant::now() + self.gap);
            match self.request(&url, to).await {
                Ok(()) => break,
                Err((error, None)) => {
                    return Err(error).with_context(|| format!("cannot read {url}"));
                }
                Err((error, _)) if attempt == ATTEMPTS => {
                    return Err(error).with_context(|| format!("cannot read {url}"));
                }
                Err((_, Some(wait))) => tokio::time::sleep(wait.max(backoff(attempt))).await,
            }
        }
        Ok(())
    }

    /// The error says how long to wait at least for another try, if one may succeed.
    async fn request(&self, url: &str, to: &Path) -> Result<(), (anyhow::Error, Option<Duration>)> {
        let lost = |e: reqwest::Error| {
            let wait = match e.status().map(|s| s.as_u16()) {
                // Limits are often per minute.
                Some(429) => Some(Duration::from_secs(60)),
                Some(400..500) => None,
                _ => Some(Duration::ZERO),
            };
            (e.without_url().into(), wait)
        };
        let response = self.client.get(url).send().await;
        let mut response = response.and_then(|r| r.error_for_status()).map_err(lost)?;
        let mut file = fs::File::create(to).map_err(|e| (e.into(), None))?;
        while let Some(chunk) = response.chunk().await.map_err(lost)? {
            file.write_all(&chunk).map_err(|e| (e.into(), None))?;
        }
        Ok(())
    }

    async fn read(&mut self, key: &str) -> Result<Vec<u8>> {
        let file = tempfile::NamedTempFile::new()?;
        self.download(key, file.path()).await?;
        Ok(fs::read(file.path())?)
    }
}

fn backoff(attempt: u32) -> Duration {
    Duration::from_secs(1 << attempt)
}

pub struct Mirrored {
    pub version: String,
    pub copied: usize,
    pub kept: usize,
    pub deleted: usize,
}

/// Copy a version of the dataset at `url` to `store`, and pass on which of the
/// versions copied before were withdrawn or expired.
pub async fn mirror(url: &str, store: Store, version: &str, per_minute: u32) -> Result<Mirrored> {
    let mut origin = Origin::new(url, per_minute)?;
    // What the dataset takes back is deleted here, so nothing else may be here.
    // The manifest of the first version comes before everything else.
    let started = !store.list("commits/").await?.is_empty();
    ensure!(
        started || store.is_empty().await?,
        "the destination has other files: name an empty one"
    );
    let host = Host {
        name: "of the mirror".into(),
        url: origin.url.clone(),
        store,
    };
    let _guard = host.store.lock().await?;
    let list = parse_list(&origin.read(SOURCE).await?)?;
    let versions = Listed::read(&list).context("the dataset has no versions of FDL v2")?;
    let wanted = wanted(&mut origin, &versions, version).await;

    // First, since the copy below can fail.
    let coming = match &wanted {
        Ok((_, _, entries)) => entries.keys().cloned().collect(),
        Err(_) => BTreeSet::new(),
    };
    let deleted = follow(&mut origin, &host.store, &list, &versions, coming).await?;

    let (wanted, raw, entries) = wanted?;
    // Before the files, so that a later run finds those of an interrupted one.
    let key = manifest_name(&wanted.commit);
    if !host.store.create(&key, raw.clone()).await? {
        let there = host.store.read(&key).await?.context("manifest is gone")?;
        ensure!(there.bytes == raw, "{key} of the mirror differs");
    }
    let keys = { entries.iter() }.map(|(path, entry)| (path.clone(), size(entry)));
    let missing = absent(&host.store, keys.collect()).await?;
    let folder = tempfile::tempdir()?;
    let file = folder.path().join("file");
    for path in &missing {
        origin.download(path, &file).await?;
        place(&host, &entries[path], &file, &HashMap::new())
            .await
            .with_context(|| format!("cannot copy {path}"))?;
        fs::remove_file(&file)?;
        eprintln!("copied {path}");
    }
    write(&host.store, &list, Some(&wanted.commit)).await?;
    Ok(Mirrored {
        version: wanted.number.to_string(),
        copied: missing.len(),
        kept: entries.len() - missing.len(),
        deleted,
    })
}

/// The version to copy, its manifest as served and the files that this names.
async fn wanted<'a>(
    origin: &mut Origin,
    versions: &'a [Listed],
    version: &str,
) -> Result<(&'a Listed, Vec<u8>, BTreeMap<String, Object>)> {
    let wanted = Listed::find(versions, version)?;
    if let Some(reason) = &wanted.withdrawn {
        bail!("version {} was withdrawn: {reason}", wanted.number);
    }
    wanted.has_data()?;
    let key = manifest_name(&wanted.commit);
    ensure!(wanted.path == key, "unexpected path {}", wanted.path);
    let raw = origin.read(&key).await?;
    let entries = entries(&wanted.verified(&raw)?)?;
    Ok((wanted, raw, entries))
}

/// Write the version list with the versions that it has already and `added`.
async fn write(store: &Store, list: &Value, added: Option<&str>) -> Result<()> {
    retry_conflicts(|| async {
        let (current, listed) = held(store).await?;
        let mut held: BTreeSet<_> = listed.into_iter().map(|v| v.commit).collect();
        held.extend(added.map(str::to_owned));
        let mut list = list.clone();
        let entries = list["resources"].as_array_mut();
        let entries = entries.context("version list has no resources")?;
        entries.retain(|e| e["fdl:commit"].as_str().is_some_and(|id| held.contains(id)));
        for entry in entries.iter_mut().filter_map(Value::as_object_mut) {
            // The Iceberg metadata names the files of the origin, so it stays there.
            entry.shift_remove("fdl:catalog");
        }
        let done = write_list(store, current, &list).await?;
        Ok(done.then_some(()))
    })
    .await
}

/// The version list of the mirror and the versions in it.
async fn held(store: &Store) -> Result<(Option<crate::store::Object>, Vec<Listed>)> {
    let current = store.read(SOURCE).await?;
    let listed = match &current {
        Some(list) => Listed::read(&parse_list(&list.bytes)?)?,
        None => Vec::new(),
    };
    Ok((current, listed))
}

/// The files that a manifest names, by path.
fn entries(manifest: &Object) -> Result<BTreeMap<String, Object>> {
    let mut found = package::documents(manifest)?;
    for table in package::tables(manifest)? {
        found.extend(with_deletes(&files(&table)?).cloned());
        found.extend(table.get(PROFILE).and_then(Value::as_object).cloned());
    }
    found.extend(manifest.get(KEPT).and_then(Value::as_object).cloned());
    let named = found.into_iter().map(|entry| {
        let path = entry.get("path").and_then(Value::as_str);
        let path = path.context("file entry without path")?.to_owned();
        ensure!(size(&entry).is_some(), "{path} has no size");
        let metadata = ["releases/", "rest/", "catalog/"];
        ensure!(
            path != SOURCE
                && !(path.starts_with("commits/") && path.ends_with(".json"))
                && !metadata.iter().any(|dir| path.starts_with(dir)),
            "{path} cannot be a file of a version"
        );
        Ok((path, entry))
    });
    named.collect()
}

fn size(entry: &Object) -> Option<u64> {
    entry.get("bytes").and_then(Value::as_u64)
}

/// Delete the files of versions that the origin withdrew or expired since they
/// were copied, also of those whose copy was interrupted, and take over the
/// version list. `live` are files to keep. The list is written after this, so
/// an interrupted run does it again.
async fn follow(
    origin: &mut Origin,
    store: &Store,
    list: &Value,
    versions: &[Listed],
    mut live: BTreeSet<String>,
) -> Result<usize> {
    let listed = held(store).await?.1;
    for old in &listed {
        ensure!(
            versions.iter().any(|v| v.commit == old.commit),
            "the destination holds version {}, which is not at {}: is it another dataset?",
            old.number,
            origin.url
        );
    }
    let mut ended = Vec::new();
    for name in store.list("commits/").await? {
        let Some(id) = name.strip_suffix(".json") else {
            continue;
        };
        let manifest = crate::withdraw::manifest(store, id).await?;
        let version = versions.iter().find(|v| v.commit == id);
        let version = version.with_context(|| format!("commit {id} is not at {}", origin.url))?;
        if manifest.contains_key(WITHDRAWN) {
            continue;
        }
        let before = listed.iter().find(|v| v.commit == id);
        if version.withdrawn.is_none() && version.expired.is_none() {
            live.extend(paths(&manifest)?);
        } else if version.withdrawn.is_some() || before.is_none_or(|v| v.expired.is_none()) {
            ended.push((version, before.is_some(), manifest));
        }
    }
    let mut deleted = 0;
    for (version, complete, manifest) in ended {
        let key = manifest_name(&version.commit);
        let mut record = None;
        if complete && version.withdrawn.is_some() {
            let bytes = origin.read(&key).await?;
            let marked: Object = serde_json::from_slice(&bytes).context("invalid record")?;
            ensure!(
                marked.contains_key(WITHDRAWN),
                "withdrawing version {} has not finished at the origin: run this again later",
                version.number
            );
            record = Some(bytes);
        }
        for path in paths(&manifest)?.difference(&live) {
            store.delete(path).await?;
            deleted += 1;
        }
        if let Some(record) = record {
            let old = store.read(&key).await?.context("manifest is gone")?;
            ensure!(
                store.replace(&key, record, old.etag.as_deref()).await?,
                "{key} changed while mirroring; run the command again"
            );
        } else if !complete {
            store.delete(&key).await?;
        }
    }
    if !listed.is_empty() {
        write(store, list, None).await?;
    }
    Ok(deleted)
}

/// A key as part of a URL. DuckLake writes `%` into the names of its files.
fn encoded(key: &str) -> String {
    let mut out = String::new();
    for byte in key.bytes() {
        match byte {
            b'a'..=b'z' | b'A'..=b'Z' | b'0'..=b'9' | b'/' | b'-' | b'_' | b'.' | b'~' | b'=' => {
                out.push(byte.into())
            }
            _ => out.push_str(&format!("%{byte:02X}")),
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keys_are_encoded_for_urls() {
        assert_eq!(
            encoded("tables/p=%E6/a b.parquet"),
            "tables/p=%25E6/a%20b.parquet"
        );
        assert_eq!(encoded("a/県#?.csv"), "a/%E7%9C%8C%23%3F.csv");
    }

    #[test]
    fn a_manifest_cannot_name_the_metadata() {
        for path in ["datapackage.json", "commits/x.json", "releases/1.0.0.json"] {
            let file = serde_json::json!({"path": path, "bytes": 1});
            let manifest = serde_json::json!({"resources": [{"name": "t", "fdl:files": [file]}]});
            assert!(entries(manifest.as_object().unwrap()).is_err(), "{path}");
        }
    }
}
