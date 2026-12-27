//! `fdl push`: copy a commit to a host and write Iceberg metadata with the host's URL.

use crate::host::{Host, absent, place};
use crate::manifest::{self, KEPT, WITHDRAWN, catalog_dir, files, manifest_name, with_deletes};
use crate::profile;
use crate::project::{Project, SOURCE};
use crate::table::{table_keys, verify_table, write_table};
use crate::versions::Listed;
use anyhow::{Context, Result, bail};
use futures::{StreamExt, TryStreamExt};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet};
use std::fs;

pub async fn push(project: &Project, host: &Host, id: &str) -> Result<()> {
    let sequence = manifest::commit_ms(id).context("invalid commit ID")?;
    let bytes = fs::read(project.commit_dir(id).join(SOURCE))
        .with_context(|| format!("commit {id} not found"))?;
    let target = manifest_name(id);
    let verify = |remote: &[u8]| -> Result<()> {
        if Sha256::digest(remote) != Sha256::digest(&bytes) {
            bail!(
                "commit {id} on host {} differs from the local commit",
                host.name
            );
        }
        Ok(())
    };
    let existing = host.store.read(&target).await?;
    if let Some(object) = &existing {
        let remote: Value = serde_json::from_slice(&object.bytes)?;
        if let Some(reason) = remote.get(WITHDRAWN) {
            bail!(
                "commit {id} was withdrawn from host {}: {reason}",
                host.name
            );
        }
        verify(&object.bytes)?;
    }
    let manifest: Map<String, Value> = serde_json::from_slice(&bytes)?;
    let namespace = manifest
        .get("fdl:id")
        .and_then(Value::as_str)
        .context("missing fdl:id")
        .and_then(|v| uuid::Uuid::parse_str(v).context("invalid fdl:id"))?;
    let resources = manifest::tables(&manifest)?;
    crate::withdraw::check(&host.store, &manifest).await?;
    // Reading every file of a large dataset on each push would take long, so
    // the contents of files that an earlier push checked are not read again.
    let checked = if existing.is_some() {
        manifest::hashes(&manifest)?
    } else {
        let mut checked = published_hashes(host).await?;
        if let Some(parent) = manifest.get("fdl:parent").and_then(Value::as_str)
            && let Some(parent) = crate::fetch::pushed_manifest(host, parent).await?
        {
            checked.extend(manifest::hashes(&parent)?);
        }
        checked.extend(host.already_read(project)?);
        checked
    };
    // A repeated push brings back files that went missing.
    let checked = &checked;
    let mut entries = Vec::new();
    for resource in &resources {
        for file in with_deletes(&files(resource)?) {
            let path = file["path"].as_str().unwrap_or_default();
            entries.push((file.clone(), project.root.join(path)));
        }
        if let Some(profile) = resource.get(manifest::PROFILE).and_then(Value::as_object) {
            let path = profile["path"].as_str().unwrap_or_default();
            entries.push((profile.clone(), profile::local(project, path)));
        }
    }
    // Tables with the same content share a profile.
    let mut seen = HashSet::new();
    entries.retain(|(file, _)| seen.insert(file["path"].clone()));
    let placed = entries
        .iter()
        .map(async |(file, local)| place(host, file, local, checked).await);
    let placed = futures::stream::iter(placed).buffer_unordered(8);
    placed.try_collect::<()>().await?;
    let mut documents = manifest::documents(&manifest)?;
    // Documents with the same content share a file.
    let mut seen = HashSet::new();
    documents.retain(|d| seen.insert(d["path"].clone()));
    let assets = &crate::assets::local(project)?;
    let placed = documents.iter().map(async |document| {
        let path = document["path"].as_str().unwrap_or_default();
        let local = match assets.get(path) {
            Some(local) if crate::manifest::is_asset(document) => local.clone(),
            _ => crate::documents::local(project, path),
        };
        place(host, document, &local, checked).await
    });
    let placed = futures::stream::iter(placed).buffer_unordered(8);
    placed.try_collect::<()>().await?;
    if let Some(kept) = manifest.get(KEPT).and_then(Value::as_object) {
        let path = kept["path"].as_str().unwrap_or_default();
        place(host, kept, &crate::fetch::local(project, path), checked).await?;
    }
    // A repeated push can fill in a catalog that an interrupted push left out.
    let write_catalog = {
        let keys = crate::rest::keys(&host.store, id, &resources)?;
        let keys = keys.into_iter().map(|key| (key, None)).collect();
        !absent(&host.store, keys).await?.is_empty()
    };
    let mut catalog = crate::rest::Catalog::default();
    let language = manifest
        .get("language")
        .and_then(Value::as_str)
        .unwrap_or("und");
    let written = resources.iter().map(async |resource| {
        let name = resource
            .get("name")
            .and_then(Value::as_str)
            .context("resource without name")?;
        let qualified = crate::manifest::qualified(name);
        let uuid = uuid::Uuid::new_v5(&namespace, qualified.as_bytes());
        let table = format!("{}{qualified}", catalog_dir(id));
        let keys = table_keys(&table, resource)?;
        let metadata = if absent(&host.store, keys).await?.is_empty() {
            verify_table(host, &table, uuid, sequence).await?
        } else {
            write_table(host, sequence, resource, language, &table, uuid).await?
        };
        let location = format!("{}{table}/metadata/v1.metadata.json", host.url);
        anyhow::Ok((qualified, location, metadata))
    });
    let written: Vec<_> = futures::stream::iter(written)
        .buffered(8)
        .try_collect()
        .await?;
    if write_catalog {
        for (qualified, location, metadata) in written {
            catalog.add(&qualified, location, metadata)?;
        }
    }
    if write_catalog {
        catalog.write(&host.store, id).await?;
    }
    if existing.is_some() {
        host.forget_read(project)?;
        return crate::fetch::pushed(project, host, id, &manifest).await;
    }
    // Only the final conditional PUT makes the commit discoverable.
    if !host.store.create(&target, bytes.clone()).await? {
        let winner = host
            .store
            .read(&target)
            .await?
            .context("manifest missing after concurrent push")?;
        verify(&winner.bytes)?;
    }
    host.forget_read(project)?;
    crate::fetch::pushed(project, host, id, &manifest).await
}

/// The hashes of the files of the latest version.
async fn published_hashes(host: &Host) -> Result<HashMap<String, String>> {
    let Some(list) = host.store.read(SOURCE).await? else {
        return Ok(HashMap::new());
    };
    let list = crate::versions::parse_list(&list.bytes)?;
    let versions = Listed::read(&list)?;
    manifest::hashes(&Listed::latest(&versions)?.manifest(host).await?)
}

/// The files that readers of a commit need and the host lacks.
pub async fn missing(host: &Host, id: &str, manifest: &Map<String, Value>) -> Result<Vec<String>> {
    // Path, and size if the manifest says.
    let mut needed = Vec::new();
    for resource in manifest::tables(manifest)? {
        let profile = resource.get(manifest::PROFILE).and_then(Value::as_object);
        for file in with_deletes(&files(&resource)?).chain(profile) {
            let path = file["path"].as_str().context("file entry without path")?;
            needed.push((path.to_owned(), file["bytes"].as_u64()));
        }
        let name = resource["name"].as_str().context("resource without name")?;
        let table = format!("{}{}", catalog_dir(id), crate::manifest::qualified(name));
        needed.extend(table_keys(&table, &resource)?);
    }
    for document in manifest::documents(manifest)? {
        let path = document["path"].as_str().context("document without path")?;
        needed.push((path.to_owned(), document["bytes"].as_u64()));
    }
    if let Some(kept) = manifest.get(KEPT) {
        let path = kept["path"].as_str().context("catalog without path")?;
        needed.push((path.to_owned(), kept["bytes"].as_u64()));
    }
    let keys = crate::rest::keys(&host.store, id, &manifest::tables(manifest)?)?;
    needed.extend(keys.into_iter().map(|key| (key, None)));
    absent(&host.store, needed).await
}
