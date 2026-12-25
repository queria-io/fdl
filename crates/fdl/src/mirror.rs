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
        let url = format!("{}{key}", self.url);
        for attempt in 1.. {
            if let Some(next) = self.next {
                tokio::time::sleep_until(next).await;
            }
            self.next = Some(Instant::now() + self.gap);
            match self.request(&url, to).await {
                Ok(()) => break,
                Err((error, again)) if !again || attempt == ATTEMPTS => {
                    return Err(error).with_context(|| format!("cannot read {url}"));
                }
                Err(_) => tokio::time::sleep(Duration::from_secs(1 << attempt)).await,
            }
        }
        Ok(())
    }

    /// The error says whether another try may succeed.
    async fn request(&self, url: &str, to: &Path) -> Result<(), (anyhow::Error, bool)> {
        let lost = |e: reqwest::Error| {
            let status = e.status();
            let again = status.is_none_or(|s| s.is_server_error() || s.as_u16() == 429);
            (e.without_url().into(), again)
        };
        let response = self.client.get(url).send().await;
        let mut response = response.and_then(|r| r.error_for_status()).map_err(lost)?;
        let mut file = fs::File::create(to).map_err(|e| (e.into(), false))?;
        while let Some(chunk) = response.chunk().await.map_err(lost)? {
            file.write_all(&chunk).map_err(|e| (e.into(), false))?;
        }
        Ok(())
    }

    async fn read(&mut self, key: &str) -> Result<Vec<u8>> {
        let file = tempfile::NamedTempFile::new()?;
        self.download(key, file.path()).await?;
        Ok(fs::read(file.path())?)
    }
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
    let host = Host {
        name: "of the mirror".into(),
        url: origin.url.clone(),
        store,
    };
    let _guard = host.store.lock().await?;
    let list = parse_list(&origin.read(SOURCE).await?)?;
    let versions = Listed::read(&list).context("the dataset has no versions of FDL v2")?;
    let wanted = Listed::find(&versions, version)?;
    if let Some(reason) = &wanted.withdrawn {
        bail!("version {} was withdrawn: {reason}", wanted.number);
    }
    wanted.has_data()?;
    let before = held(&host.store).await?.1;
    for old in &before {
        ensure!(
            versions.iter().any(|v| v.commit == old.commit),
            "the destination holds version {}, which is not at {}: is it another dataset?",
            old.number,
            origin.url
        );
    }

    let key = manifest_name(&wanted.commit);
    ensure!(wanted.path == key, "unexpected path {}", wanted.path);
    let raw = origin.read(&key).await?;
    let manifest = wanted.verified(&raw)?;
    let entries = entries(&manifest)?;
    let keys = { entries.iter() }.map(|(path, entry)| (path.clone(), entry["bytes"].as_u64()));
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
    if !host.store.create(&key, raw.clone()).await? {
        let there = host.store.read(&key).await?.context("manifest is gone")?;
        ensure!(there.bytes == raw, "{key} of the mirror differs");
    }

    let deleted = follow(&mut origin, &host.store, &versions, &before).await?;
    retry_conflicts(|| async {
        let (current, listed) = held(&host.store).await?;
        let mut held: BTreeSet<_> = listed.into_iter().map(|v| v.commit).collect();
        held.insert(wanted.commit.clone());
        let mut list = list.clone();
        let entries = list["resources"].as_array_mut();
        let entries = entries.context("version list has no resources")?;
        entries.retain(|e| e["fdl:commit"].as_str().is_some_and(|id| held.contains(id)));
        for entry in entries.iter_mut().filter_map(Value::as_object_mut) {
            // The Iceberg metadata names the files of the origin, so it stays there.
            entry.shift_remove("fdl:catalog");
        }
        let done = write_list(&host.store, current, &list).await?;
        Ok(done.then_some(()))
    })
    .await?;
    Ok(Mirrored {
        version: wanted.number.to_string(),
        copied: missing.len(),
        kept: entries.len() - missing.len(),
        deleted,
    })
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
        let path = entry["path"].as_str().context("file entry without path")?;
        Ok((path.to_owned(), entry))
    });
    named.collect()
}

/// Delete the files of versions that the origin withdrew or expired since they
/// were copied. The list is written after this, so an interrupted run does it
/// again.
async fn follow(
    origin: &mut Origin,
    store: &Store,
    versions: &[Listed],
    before: &[Listed],
) -> Result<usize> {
    let gone = |v: &Listed| v.withdrawn.is_some() || v.expired.is_some();
    let mut ended = Vec::new();
    let mut live = BTreeSet::new();
    for old in before {
        let now = versions.iter().find(|v| v.commit == old.commit);
        let now = now.context("a version left the origin")?;
        let newly = now.withdrawn.is_some() && old.withdrawn.is_none()
            || now.expired.is_some() && !gone(old);
        if newly {
            ended.push(now);
        } else if !gone(old) {
            live.extend(paths(
                &crate::withdraw::manifest(store, &old.commit).await?,
            )?);
        }
    }
    let mut deleted = 0;
    for version in ended {
        let manifest = crate::withdraw::manifest(store, &version.commit).await?;
        // An interrupted run may have replaced it already.
        if manifest.contains_key(WITHDRAWN) {
            continue;
        }
        let key = manifest_name(&version.commit);
        let mut record = None;
        if version.withdrawn.is_some() {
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
        }
    }
    Ok(deleted)
}
