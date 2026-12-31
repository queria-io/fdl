//! `fdl export`: standalone normalized FDL metadata export.

use crate::descriptions::{self, Document};
use crate::disk::{slashed, write_json};
use crate::documents::mediatype;
use crate::manifest::{ABOUT, LANGUAGE, LINKS, MANIFEST_SCHEMA, ROLE, TRANSLATION_OF};
use crate::project::{Project, SOURCE};
use crate::read::Dataset;
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::fs;
use std::path::Path;
use tempfile::TempDir;

pub struct Options<'a> {
    pub output: Option<&'a Path>,
    pub out_dir: Option<&'a Path>,
    pub meta_only: bool,
    pub to: Option<&'a str>,
    pub from: Option<&'a str>,
    pub version: Option<&'a str>,
}

/// Export normalized FDL metadata JSON (to stdout, `-o FILE`, or `--out-dir DIR`).
pub async fn export(dir: &Path, opts: Options<'_>) -> Result<Option<String>> {
    if opts.from.is_some() || opts.to.is_some() {
        return export_published(dir, opts).await;
    }
    let project = Project::open(dir)?;
    let checked = if opts.meta_only {
        descriptions::load_meta_only(&project)?
    } else {
        descriptions::read(&project, None)?
    };
    let docs = checked.documents.clone();
    let mut manifest = checked.manifest()?;
    for table in manifest["resources"]
        .as_array_mut()
        .into_iter()
        .flatten()
        .filter(|r| crate::manifest::is_table(r))
    {
        table.as_object_mut().unwrap().shift_remove("path");
    }
    manifest.insert("$schema".into(), json!(MANIFEST_SCHEMA));

    if let Some(out_dir) = opts.out_dir {
        let stage = prepare_staging_dir(out_dir)?;
        let doc_resources = write_bundle_documents(&project, &docs, stage.path())?;
        let resources = manifest
            .entry("resources")
            .or_insert_with(|| json!([]))
            .as_array_mut()
            .context("manifest has no resources array")?;
        resources.extend(doc_resources);
        write_json(&stage.path().join(SOURCE), &Value::Object(manifest))?;
        commit_staging_dir(stage, out_dir)?;
        return Ok(None);
    }

    // Single-JSON local export: omit `fdl:commit` and `created`, reference workspace paths for documents.
    let doc_resources = workspace_documents(&project, &docs)?;
    let resources = manifest
        .entry("resources")
        .or_insert_with(|| json!([]))
        .as_array_mut()
        .context("manifest has no resources array")?;
    resources.extend(doc_resources);
    emit_json(&Value::Object(manifest), opts.output)
}

async fn export_published(dir: &Path, opts: Options<'_>) -> Result<Option<String>> {
    let dataset = Dataset::open(dir, opts.to, opts.from).await?;
    let version = opts.version.unwrap_or("latest");
    let manifest = dataset.manifest(version).await?;

    if let Some(out_dir) = opts.out_dir {
        let stage = prepare_staging_dir(out_dir)?;
        for doc in crate::manifest::documents(&manifest)? {
            let rel = doc["path"]
                .as_str()
                .context("published document resource is missing \"path\"")?;
            let expected_hex = validate_asset_path(rel)?;
            let expected_hash = doc["hash"]
                .as_str()
                .with_context(|| format!("published document {rel:?} is missing \"hash\""))?;
            ensure!(
                expected_hash == format!("sha256:{expected_hex}"),
                "published document {rel:?} hash {expected_hash:?} does not match path"
            );
            let bytes = dataset
                .find(rel)
                .await?
                .with_context(|| format!("missing published document {rel}"))?;
            let actual_hex = hex::encode(Sha256::digest(&bytes));
            ensure!(
                actual_hex == expected_hex,
                "published document {rel} SHA-256 mismatch (expected {expected_hex}, got {actual_hex})"
            );
            let dest = stage.path().join(rel);
            if let Some(parent) = dest.parent() {
                fs::create_dir_all(parent)?;
            }
            fs::write(&dest, &bytes)?;
        }
        write_json(&stage.path().join(SOURCE), &Value::Object(manifest))?;
        commit_staging_dir(stage, out_dir)?;
        return Ok(None);
    }

    emit_json(&Value::Object(manifest), opts.output)
}

/// Validate that a published document/asset path is strictly `assets/<64-lowercase-hex>`.
fn validate_asset_path(rel: &str) -> Result<&str> {
    let Some(hex) = rel.strip_prefix("assets/") else {
        bail!("invalid asset path {rel:?}: expected assets/<sha256>");
    };
    let valid = hex.len() == 64 && hex.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'));
    ensure!(
        valid,
        "invalid asset path {rel:?}: expected 64 lowercase hex digits"
    );
    Ok(hex)
}

/// Refuse to overwrite a non-empty existing directory and create a sibling staging dir
/// on the same filesystem so failures never leave partial output behind.
fn prepare_staging_dir(out_dir: &Path) -> Result<TempDir> {
    if out_dir.exists() {
        ensure!(
            out_dir.is_dir(),
            "output path {} already exists and is not a directory",
            out_dir.display()
        );
        if fs::read_dir(out_dir)?.next().is_some() {
            bail!(
                "output directory {} already exists and is not empty",
                out_dir.display()
            );
        }
    }
    let parent = match out_dir.parent() {
        Some(p) if !p.as_os_str().is_empty() => p,
        _ => Path::new("."),
    };
    fs::create_dir_all(parent)?;
    tempfile::tempdir_in(parent)
        .with_context(|| format!("cannot create staging directory in {}", parent.display()))
}

fn commit_staging_dir(stage: TempDir, out_dir: &Path) -> Result<()> {
    if out_dir.exists() {
        fs::remove_dir(out_dir).with_context(|| {
            format!(
                "output directory {} is no longer empty or cannot be replaced",
                out_dir.display()
            )
        })?;
    }
    let stage_path = stage.keep();
    if let Err(err) = fs::rename(&stage_path, out_dir) {
        let _ = fs::remove_dir_all(&stage_path);
        return Err(err)
            .with_context(|| format!("cannot move exported bundle to {}", out_dir.display()));
    }
    Ok(())
}

fn emit_json(value: &Value, output: Option<&Path>) -> Result<Option<String>> {
    if let Some(path) = output {
        write_json(path, value)?;
        Ok(None)
    } else {
        let text = serde_json::to_string_pretty(value)?;
        Ok(Some(text))
    }
}

fn doc_bytes(project: &Project, doc: &Document) -> Result<Vec<u8>> {
    match &doc.body {
        Some(body) => Ok(body.as_bytes().to_vec()),
        None => {
            let file = project.root.join(&doc.path);
            fs::read(&file).with_context(|| format!("cannot read {}", file.display()))
        }
    }
}

fn doc_resource(doc: &Document, path: String, bytes: &[u8]) -> Value {
    let hash = hex::encode(Sha256::digest(bytes));
    let name = slashed(&doc.path);
    let mut resource = json!({
        "name": name,
        "path": path,
        "bytes": bytes.len(),
        "hash": format!("sha256:{hash}"),
    });
    if let Some(mt) = mediatype(&doc.path) {
        resource["mediatype"] = json!(mt);
    }
    if !doc.about.is_empty() {
        resource[ABOUT] = json!(doc.about);
    }
    if let Some(role) = doc.role {
        resource[ROLE] = json!(role);
    }
    if let Some((of, lang)) = &doc.translation {
        resource[TRANSLATION_OF] = json!(slashed(of));
        resource[LANGUAGE] = json!(lang);
    }
    if !doc.links.is_empty() {
        let links: Vec<_> = doc.links.iter().map(|p| slashed(p)).collect();
        resource[LINKS] = json!(links);
    }
    resource
}

fn workspace_documents(project: &Project, docs: &[Document]) -> Result<Vec<Value>> {
    let mut out = Vec::with_capacity(docs.len());
    for doc in docs {
        let bytes = doc_bytes(project, doc)?;
        out.push(doc_resource(doc, slashed(&doc.path), &bytes));
    }
    out.sort_by(|a, b| a["name"].as_str().cmp(&b["name"].as_str()));
    Ok(out)
}

fn write_bundle_documents(
    project: &Project,
    docs: &[Document],
    out_dir: &Path,
) -> Result<Vec<Value>> {
    let mut out = Vec::with_capacity(docs.len());
    for doc in docs {
        let bytes = doc_bytes(project, doc)?;
        let hash = hex::encode(Sha256::digest(&bytes));
        let rel = format!("assets/{hash}");
        let dest = out_dir.join(&rel);
        if let Some(parent) = dest.parent() {
            fs::create_dir_all(parent)?;
        }
        fs::write(&dest, &bytes)?;
        out.push(doc_resource(doc, rel, &bytes));
    }
    out.sort_by(|a, b| a["name"].as_str().cmp(&b["name"].as_str()));
    Ok(out)
}
