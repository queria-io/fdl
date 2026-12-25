//! Documents in commits: guides, images and other files for people to read.
//!
//! Each is a resource of the manifest with a `path`, stored under the hash of
//! its content. FDL carries them and leaves it to readers how to show them.

use crate::descriptions::Document;
use crate::package::{Project, STATE_DIR};
use anyhow::{Context, Result};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::fs;
use std::path::{Path, PathBuf};

/// The schemas and tables that a document is about, and "" for the dataset.
pub const ABOUT: &str = "fdl:about";
/// `guide` or `image`, and `asset` for a file that a table names.
pub const ROLE: &str = "fdl:role";
/// The names of the documents that a document links to.
pub const LINKS: &str = "fdl:links";
/// The name of the guide that a document translates.
pub const TRANSLATION_OF: &str = "fdl:translationOf";
/// The BCP 47 tag of the language of a translation.
pub const LANGUAGE: &str = "fdl:language";

/// Where a document is kept on the author's machine until it is pushed.
pub fn local(project: &Project, path: &str) -> PathBuf {
    project.root.join(STATE_DIR).join(path)
}

/// Copy the documents and return their resources.
pub fn store(project: &Project, documents: &[Document]) -> Result<Vec<Value>> {
    let resources = documents.iter().map(|d| store_one(project, d));
    let mut resources = resources.collect::<Result<Vec<_>>>()?;
    // As `restore` orders them.
    resources.sort_by(|a, b| a["name"].as_str().cmp(&b["name"].as_str()));
    Ok(resources)
}

/// The path in the dataset, with slashes.
fn name(path: &Path) -> Result<String> {
    let parts = path.iter().map(|part| part.to_str());
    let parts = parts.collect::<Option<Vec<_>>>();
    let parts = parts.with_context(|| format!("{} is not UTF-8", path.display()))?;
    Ok(parts.join("/"))
}

fn store_one(project: &Project, document: &Document) -> Result<Value> {
    let file = project.root.join(&document.path);
    let bytes = match &document.body {
        Some(body) => body.as_bytes().to_vec(),
        None => fs::read(&file).with_context(|| format!("cannot read {}", file.display()))?,
    };
    let hash = hex::encode(Sha256::digest(&bytes));
    let path = format!("assets/{hash}");
    let copy = local(project, &path);
    fs::create_dir_all(copy.parent().unwrap())?;
    fs::write(&copy, &bytes)?;
    let mut resource = json!({
        "name": name(&document.path)?,
        "path": path,
        "bytes": bytes.len(),
        "hash": format!("sha256:{hash}"),
    });
    if let Some(mediatype) = mediatype(&document.path) {
        resource["mediatype"] = json!(mediatype);
    }
    if !document.about.is_empty() {
        resource[ABOUT] = json!(document.about);
    }
    if let Some(role) = document.role {
        resource[ROLE] = json!(role);
    }
    if let Some((of, language)) = &document.translation {
        resource[TRANSLATION_OF] = json!(name(of)?);
        resource[LANGUAGE] = json!(language);
    }
    if !document.links.is_empty() {
        let links = document.links.iter().map(|path| name(path));
        resource[LINKS] = json!(links.collect::<Result<Vec<_>>>()?);
    }
    Ok(resource)
}

pub fn mediatype(path: &Path) -> Option<&'static str> {
    let extension = path.extension()?.to_str()?.to_ascii_lowercase();
    Some(match extension.as_str() {
        "md" => "text/markdown",
        "txt" => "text/plain",
        "csv" => "text/csv",
        "html" => "text/html",
        "json" => "application/json",
        "pdf" => "application/pdf",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "gif" => "image/gif",
        "webp" => "image/webp",
        "svg" => "image/svg+xml",
        "xml" => "application/xml",
        "zip" => "application/zip",
        "pmtiles" => "application/vnd.pmtiles",
        _ => return None,
    })
}
