//! `fdl export`: standalone normalized Data Package 2.0 metadata export.

use crate::descriptions::{self, Document};
use crate::disk::{slashed, write_json};
use crate::documents::mediatype;
use crate::manifest::{ABOUT, LANGUAGE, LINKS, MANIFEST_SCHEMA, ROLE, TRANSLATION_OF, is_document};
use crate::project::{Project, SOURCE};
use crate::read::Dataset;
use anyhow::{Context, Result};
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use std::fs;
use std::path::Path;

pub struct Options<'a> {
    pub output: Option<&'a Path>,
    pub out_dir: Option<&'a Path>,
    pub meta_only: bool,
    pub to: Option<&'a str>,
    pub from: Option<&'a str>,
    pub version: Option<&'a str>,
}

/// Export normalized Data Package 2.0 JSON (to stdout, `-o FILE`, or `--out-dir DIR`).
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
    manifest.insert("$schema".into(), json!(MANIFEST_SCHEMA));

    if let Some(out_dir) = opts.out_dir {
        fs::create_dir_all(out_dir)?;
        let doc_resources = write_bundle_documents(&project, &docs, out_dir)?;
        let resources = manifest
            .entry("resources")
            .or_insert_with(|| json!([]))
            .as_array_mut()
            .context("manifest has no resources array")?;
        resources.extend(doc_resources);
        write_json(&out_dir.join(SOURCE), &Value::Object(manifest))?;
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
        fs::create_dir_all(out_dir)?;
        for doc in crate::manifest::documents(&manifest)? {
            if let Some(rel) = doc["path"].as_str()
                && let Some(bytes) = dataset.find(rel).await?
            {
                let dest = out_dir.join(rel);
                if let Some(parent) = dest.parent() {
                    fs::create_dir_all(parent)?;
                }
                fs::write(&dest, bytes)?;
            }
        }
        write_json(&out_dir.join(SOURCE), &Value::Object(manifest))?;
        return Ok(None);
    }

    emit_json(&Value::Object(manifest), opts.output)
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

#[allow(dead_code)]
fn _keep_import(_: &Map<String, Value>) {
    let _ = is_document;
}
