//! `fdl push`: copy a commit to a host and write Iceberg metadata with the host's URL.

use crate::host::{Host, absent, place};
use crate::manifest::{self, StoredFile, catalog_dir, dataset_id, default_language, manifest_name};
use crate::profile;
use crate::project::{Project, SOURCE};
use crate::table::{table_keys, verify_table, write_table};
use crate::versions::Listed;
use anyhow::{Context, Result, bail};
use futures::{StreamExt, TryStreamExt};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet};

use std::path::PathBuf;

pub async fn push(project: &Project, host: &Host, id: &str) -> Result<()> {
    host.store
        .exclusive(async {
            let sequence = manifest::commit_ms(id).context("invalid commit ID")?;
            let target = manifest_name(id);
            let existing = crate::versions::stored_object(&host.store, id)
                .await?
                .map(|(_, object)| object);
            let bytes = crate::local::distribution(
                project,
                id,
                existing.as_ref().map(|o| o.bytes.as_slice()),
            )?;
            let verify = |remote: &[u8]| -> Result<()> {
                if Sha256::digest(remote) != Sha256::digest(&bytes) {
                    bail!(
                        "commit {id} on host {} differs from the local commit",
                        host.name
                    );
                }
                Ok(())
            };
            if let Some(object) = &existing {
                verify(&object.bytes)?;
            }
            if let Some(current) = crate::releases::current(&host.store).await? {
                let listed = Listed::read(&crate::versions::parse_list(&current.bytes)?)?;
                crate::versions::check_expired(&listed, Some(&serde_json::json!(id)))?;
            }
            Box::pin(crate::local::recover_catalog(project, host, id)).await?;
            let manifest = project.commit_manifest(id)?;
            let namespace = dataset_id(&manifest)
                .context("missing dataset id")
                .and_then(|v| uuid::Uuid::parse_str(v).context("invalid dataset id"))?;
            let resources = manifest::tables(&manifest)?;
            // Reading every file of a large dataset on each push would take long, so
            // the contents of files that an earlier push checked are not read again.
            let checked = if existing.is_some() {
                manifest::hashes(&manifest)?
            } else {
                let mut checked = published_hashes(host).await?;
                if let Some(parent) = manifest.get("fdl:parent").and_then(Value::as_str)
                    && let Some(parent) = crate::fetch::pushed_manifest(host, parent).await?
                {
                    checked.extend(manifest::hashes(
                        &crate::local::remote(host, parent).await?,
                    )?);
                }
                checked.extend(host.already_read(project)?);
                checked
            };
            // A repeated push brings back files that went missing.
            let checked = &checked;
            let mut entries = Vec::new();
            for resource in &resources {
                for file in manifest::table_files(&manifest.tables, resource)? {
                    let local = match resource.get(manifest::PROFILE) {
                        Some(profile) if profile["path"] == file.path => {
                            profile::local(project, &file.path)
                        }
                        _ => project.root.join(&file.path),
                    };
                    entries.push((file, local));
                }
            }
            // Tables with the same content share a profile.
            place_all(host, entries, checked).await?;
            let assets = crate::assets::local(project)?;
            let listed = manifest::assets(&manifest)?;
            let documents = manifest::document_files(&manifest)?
                .into_iter()
                .map(|file| {
                    let local = match assets.get(&file.path) {
                        Some(local) if listed.iter().any(|a| a["path"] == file.path) => {
                            local.clone()
                        }
                        _ => crate::documents::local(project, &file.path),
                    };
                    (file, local)
                });
            // Documents with the same content share a file.
            place_all(host, documents.collect(), checked).await?;
            if let Some(kept) = manifest::catalog_file(&manifest)? {
                let local = crate::fetch::local(project, &kept.path);
                place(host, &kept, &local, checked).await?;
            }
            // A repeated push can fill in a catalog that an interrupted push left out.
            let write_catalog = {
                let keys = crate::rest::keys(&host.store, id, &resources)?;
                let keys = keys.into_iter().map(|key| (key, None)).collect();
                !absent(&host.store, keys).await?.is_empty()
            };
            let mut catalog = crate::rest::Catalog::default();
            let language = default_language(&manifest);
            let written = resources.iter().map(async |resource| {
                let name = resource
                    .get("name")
                    .and_then(Value::as_str)
                    .context("resource without name")?;
                let qualified = crate::manifest::qualified(name);
                let uuid = uuid::Uuid::new_v5(&namespace, qualified.as_bytes());
                let table = format!("{}{qualified}", catalog_dir(id));
                let files = manifest::scan(&manifest.tables, name)?;
                let keys = table_keys(&table, files)?;
                let metadata = if absent(&host.store, keys).await?.is_empty() {
                    verify_table(host, &table, uuid, sequence).await?
                } else {
                    write_table(
                        host, sequence, resource, language, &table, uuid, None, files,
                    )
                    .await?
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
            // A byte-identical earlier push can predate Iceberg hash and
            // delete-source properties. Keep its inventory for those tables.
            // For a new push, verify what we just wrote through Iceberg.
            let descriptor = match &existing {
                Some(object) => manifest::parse_manifest(&object.bytes)?,
                None => manifest.descriptor.clone(),
            };
            let uploaded = crate::local::remote(host, descriptor).await?;
            anyhow::ensure!(
                uploaded.tables == manifest.tables
                    // Published inventories and old local commits lack the
                    // in-memory Puffin vectors and geometry hints.
                    || ((existing.is_some() || !project.commit_dir(id).join("catalog").try_exists()?)
                        && serde_json::to_value(&uploaded.tables)?
                            == serde_json::to_value(&manifest.tables)?),
                "Iceberg tables on {} differ from local commit {id}",
                host.name
            );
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
        })
        .await
}

/// Place each file and its local copy, once for each path.
async fn place_all(
    host: &Host,
    mut files: Vec<(StoredFile, PathBuf)>,
    checked: &HashMap<String, String>,
) -> Result<()> {
    let mut seen = HashSet::new();
    files.retain(|(file, _)| seen.insert(file.path.clone()));
    let placed = files
        .iter()
        .map(async |(file, local)| place(host, file, local, checked).await);
    let placed = futures::stream::iter(placed).buffer_unordered(8);
    placed.try_collect().await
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
pub async fn missing(host: &Host, id: &str, manifest: &manifest::Snapshot) -> Result<Vec<String>> {
    let files = manifest::all_files(manifest)?.into_iter();
    let mut needed: Vec<_> = files.map(StoredFile::key).collect();
    for resource in manifest::tables(manifest)? {
        let name = resource["name"].as_str().context("resource without name")?;
        let table = format!("{}{}", catalog_dir(id), crate::manifest::qualified(name));
        needed.extend(table_keys(&table, manifest::scan(&manifest.tables, name)?)?);
    }
    let keys = crate::rest::keys(&host.store, id, &manifest::tables(manifest)?)?;
    needed.extend(keys.into_iter().map(|key| (key, None)));
    absent(&host.store, needed).await
}
