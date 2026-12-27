//! Hosts of `fdl:publish`: where files are written, and where readers get them.

use crate::checksum;
use crate::disk;
use crate::manifest::manifest_name;
use crate::project::{self, Project, STATE_DIR};
use crate::store::Store;

use anyhow::{Context, Result, bail};
use futures::{StreamExt, TryStreamExt};
use serde_json::{Map, Value, json};
use std::collections::HashMap;
use std::fs;
use std::path::{Component, Path};

/// Where a host is served from (`url`) and where FDL writes its files (`store`).
pub struct Host {
    pub name: String,
    pub url: String,
    pub store: Store,
}

/// The files that `fdl commit` read from a store, by the URL of the host.
const READ: &str = "read.json";

impl Host {
    /// Keep the hashes that `fdl commit` found, so that push does not read the
    /// same files again.
    pub fn note_read(&self, project: &Project, hashes: &HashMap<String, String>) -> Result<()> {
        let mut all = self.already_read(project)?;
        all.extend(hashes.iter().map(|(k, v)| (k.clone(), v.clone())));
        let path = project.root.join(STATE_DIR).join(READ);
        disk::write_json(&path, &json!({ &self.url: all }))
    }

    /// The hashes of the files that were read from this host.
    pub fn already_read(&self, project: &Project) -> Result<HashMap<String, String>> {
        let path = project.root.join(STATE_DIR).join(READ);
        if !path.is_file() {
            return Ok(HashMap::new());
        }
        let read = disk::read_object(&path)?.remove(&self.url);
        let read = read.map(serde_json::from_value).transpose()?;
        Ok(read.unwrap_or_default())
    }

    /// The pushed commit has the hashes from here on.
    pub fn forget_read(&self, project: &Project) -> Result<()> {
        if !self.already_read(project)?.is_empty() {
            fs::remove_file(project.root.join(STATE_DIR).join(READ))?;
        }
        Ok(())
    }
}

/// Read a host from `fdl:publish` in the source datapackage.json.
/// Without a name, the only host or the one named `default` is used.
pub async fn host(project: &Project, name: Option<&str>) -> Result<Host> {
    let source = project.source()?;
    let (name, config) = config(&source, name)?;
    if config.get("dir").is_some() {
        bail!("host {name:?}: rename `dir` to `store` in fdl:publish");
    }
    let store = config
        .get("store")
        .and_then(Value::as_str)
        .context("host needs a `store` to write to")?;
    Ok(Host {
        name: name.to_string(),
        url: address(config)?,
        store: Store::open(&project.root, store).await?,
    })
}

/// Where `fdl serve` answers unless the host has another URL.
const LOCAL_URL: &str = "http://localhost:8000/";

/// `fdl host add`: name a host in the source datapackage.json. Returns its URL.
pub fn add_host(project: &Project, name: &str, url: Option<&str>, store: &str) -> Result<String> {
    project::check_name(name)?;
    crate::store::check_location(store)?;
    let url = match url {
        Some(url) => root(url)?,
        None if store.contains("://") => {
            bail!("say where readers get the files, with --url https://...")
        }
        None => LOCAL_URL.to_owned(),
    };
    let mut source = project.source()?;
    let hosts = source.entry("fdl:publish").or_insert_with(|| json!({}));
    let hosts = hosts
        .as_object_mut()
        .context("\"fdl:publish\" in datapackage.json must be an object")?;
    if hosts.contains_key(name) {
        bail!(
            "host {name:?} is already in \"fdl:publish\" of datapackage.json: edit it there, or add another one with --name"
        );
    }
    hosts.insert(name.into(), json!({"url": url, "store": store}));
    project.write_source(&source)?;
    let store = Path::new(store);
    if url == LOCAL_URL
        && store
            .components()
            .all(|c| matches!(c, Component::Normal(_)))
    {
        project::ignore(project, &format!("{}/", store.display()))?;
    }
    Ok(url)
}

/// Name, URL and store of each host.
pub fn hosts(project: &Project) -> Result<Vec<(String, String, String)>> {
    let source = project.source()?;
    let hosts = source.get("fdl:publish").and_then(Value::as_object);
    let text = |host: &Value, key: &str| host[key].as_str().unwrap_or("-").to_owned();
    let hosts = hosts.into_iter().flatten();
    Ok(hosts
        .map(|(name, host)| (name.clone(), text(host, "url"), text(host, "store")))
        .collect())
}

/// Where readers find the host that a command without a name takes, if one is clear.
pub fn default_url(source: &Map<String, Value>) -> Option<String> {
    address(config(source, None).ok()?.1).ok()
}

fn config<'a>(
    source: &'a Map<String, Value>,
    name: Option<&'a str>,
) -> Result<(&'a str, &'a Value)> {
    let hosts = source
        .get("fdl:publish")
        .and_then(Value::as_object)
        .context("no hosts: add one with `fdl host add <FOLDER>`")?;
    Ok(match name {
        Some(n) => (
            n,
            hosts
                .get(n)
                .with_context(|| format!("host {n:?} is not in \"fdl:publish\""))?,
        ),
        None if hosts.len() == 1 => hosts.iter().next().map(|(k, v)| (k.as_str(), v)).unwrap(),
        None => (
            "default",
            hosts
                .get("default")
                .context("several hosts are configured: name one")?,
        ),
    })
}

fn address(config: &Value) -> Result<String> {
    let url = config
        .get("url")
        .and_then(Value::as_str)
        .context("host needs a \"url\"")?;
    root(url).context("invalid host url")
}

/// The URL of a dataset, with a slash at the end.
pub fn root(url: &str) -> Result<String> {
    if !(url.starts_with("https://") || url.starts_with("http://") || url.starts_with("file://")) {
        bail!("the URL must start with https://, http:// or file://");
    }
    Ok(if url.ends_with('/') {
        url.to_string()
    } else {
        format!("{url}/")
    })
}

/// Whether the host has the manifest of a commit, which push writes last.
pub async fn is_pushed(host: &Host, id: &str) -> Result<bool> {
    uuid::Uuid::parse_str(id).context("invalid commit ID")?;
    Ok(host.store.read(&manifest_name(id)).await?.is_some())
}

/// Which of these keys the store lacks or holds with another size.
pub async fn absent(store: &Store, keys: Vec<(String, Option<u64>)>) -> Result<Vec<String>> {
    let checks = keys.into_iter().map(async |(path, bytes)| {
        let found = store.matches(&path, None, bytes.unwrap_or(0)).await?;
        let ok = found.is_some_and(|same| same || bytes.is_none());
        anyhow::Ok((!ok).then_some(path))
    });
    let checked: Vec<_> = futures::stream::iter(checks)
        .buffered(16)
        .try_collect()
        .await?;
    Ok(checked.into_iter().flatten().collect())
}

/// Reuse existing objects only if they agree with the frozen file entry. For
/// files whose hash is in `checked`, the size is enough.
pub async fn place(
    host: &Host,
    file: &Map<String, Value>,
    local: &Path,
    checked: &HashMap<String, String>,
) -> Result<()> {
    let path = file
        .get("path")
        .and_then(Value::as_str)
        .context("file entry without path")?;
    let bytes = file
        .get("bytes")
        .and_then(Value::as_u64)
        .context("file entry without bytes")?;
    let hash = file.get("hash").and_then(Value::as_str);
    // Servers check the kept catalog too, whose hash is only in the manifest.
    let kept = path.starts_with("commits/") && path.ends_with(".db");
    let kept = hash
        .filter(|_| kept)
        .and_then(|h| h.strip_prefix("sha256:"));
    if let (Store::S3(op), Some(name)) = (&host.store, checksum::named(path).or(kept)) {
        match checksum::recorded(op, path).await? {
            Some(found) if found == name => return Ok(()),
            Some(_) => bail!(
                "{path} already exists on host {} with different content",
                host.name
            ),
            // Without a checksum it is sent again, so that the store has one.
            None if local.try_exists()? => {
                if disk::sha256_file(local)? != name {
                    bail!("{path} in the dataset differs from the commit");
                }
                let mediatype = file.get("mediatype").and_then(Value::as_str);
                return checksum::upload(op, path, local, name, mediatype).await;
            }
            None => {}
        }
    }
    let unread = hash.filter(|h| checked.get(path).is_none_or(|known| known != h));
    let mut existing = host.store.matches(path, unread, bytes).await?;
    if existing.is_none() {
        if !local.try_exists()? {
            bail!("{path} is neither on host {} nor in the dataset", host.name);
        }
        let valid = match hash {
            Some(h) => format!("sha256:{}", disk::sha256_file(local)?) == h,
            None => fs::metadata(local)?.len() == bytes,
        };
        if !valid {
            bail!("{path} in the dataset differs from the commit");
        }
        let mediatype = file.get("mediatype").and_then(Value::as_str);
        if host.store.upload(path, local, mediatype).await? {
            return Ok(());
        }
        // Another writer created the key after our initial existence check.
        existing = host.store.matches(path, hash, bytes).await?;
    }
    if existing == Some(true) {
        return Ok(());
    }
    bail!(
        "{path} already exists on host {} with different content",
        host.name
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[tokio::test]
    async fn rejects_legacy_dir() {
        let tmp = tempfile::tempdir().unwrap();
        let project = Project {
            root: tmp.path().to_owned(),
        };
        let data =
            serde_json::json!({"fdl:publish":{"local":{"url":"https://example.org","dir":"site"}}});
        project.write_source(data.as_object().unwrap()).unwrap();
        let error = host(&project, None).await.err().unwrap().to_string();
        assert!(error.contains("dir") && error.contains("store"));
    }
}
