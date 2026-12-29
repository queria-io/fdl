//! The dataset directory: the source datapackage.json and FDL's own files.

use crate::disk::{read_object, write_json};
use anyhow::{Context, Result, bail};
use serde_json::{Map, Value, json};
use std::fs;
use std::path::{Path, PathBuf};

pub const SOURCE: &str = "datapackage.json";
pub const LOCKFILE: &str = "fdl-lock.json";
pub const STATE_DIR: &str = ".fdl";
const PROFILE: &str = crate::manifest::DATASET_SCHEMA;

/// A dataset directory on the author's machine.
pub struct Project {
    pub root: PathBuf,
}

impl Project {
    pub fn open(root: &Path) -> Result<Self> {
        if !root.join(SOURCE).is_file() {
            bail!(
                "{} not found in {}; run `fdl init` first",
                SOURCE,
                root.display()
            );
        }
        Ok(Self {
            root: root.to_path_buf(),
        })
    }

    pub fn source(&self) -> Result<Map<String, Value>> {
        read_object(&self.root.join(SOURCE))
    }

    pub fn write_source(&self, source: &Map<String, Value>) -> Result<()> {
        write_json(&self.root.join(SOURCE), &Value::Object(source.clone()))
    }

    pub fn commit_dir(&self, id: &str) -> PathBuf {
        self.root.join(STATE_DIR).join("commits").join(id)
    }

    /// The latest commit, if any.
    pub fn head(&self) -> Result<Option<String>> {
        let path = self.root.join(STATE_DIR).join("HEAD");
        if !path.exists() {
            return Ok(None);
        }
        Ok(Some(fs::read_to_string(path)?.trim().to_string()))
    }

    pub fn commit_manifest(&self, id: &str) -> Result<Map<String, Value>> {
        let bytes = fs::read(self.commit_dir(id).join(SOURCE))
            .with_context(|| format!("commit {id} not found"))?;
        crate::manifest::parse_manifest(&bytes).with_context(|| format!("invalid commit {id}"))
    }
}

/// `fdl init`: create datapackage.json, README.md and .gitignore.
pub fn init(root: &Path, name: Option<&str>) -> Result<()> {
    let source = root.join(SOURCE);
    if source.exists() {
        bail!("{} already exists", source.display());
    }
    fs::create_dir_all(root)?;
    let name = match name {
        Some(n) => n.to_string(),
        None => root
            .canonicalize()?
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or("dataset")
            .to_lowercase(),
    };
    check_name(&name)?;
    write_json(
        &source,
        &json!({
            "$schema": PROFILE,
            "id": uuid::Uuid::now_v7().to_string(),
            "name": name,
            "resources": []
        }),
    )?;
    let readme = root.join("README.md");
    if !readme.exists() {
        fs::write(&readme, format!("# {name}\n"))?;
    }
    let ignore = root.join(".gitignore");
    if !ignore.exists() {
        fs::write(&ignore, ".fdl/\ntables/\n")?;
    }
    Ok(())
}

/// Keep files that are made again from the source out of Git.
pub fn ignore(project: &Project, line: &str) -> Result<()> {
    let path = project.root.join(".gitignore");
    let mut text = match path.exists() {
        true => fs::read_to_string(&path)?,
        false => String::new(),
    };
    if !text
        .lines()
        .any(|l| l.trim_matches('/') == line.trim_matches('/'))
    {
        if !text.is_empty() && !text.ends_with('\n') {
            text.push('\n');
        }
        fs::write(path, format!("{text}{line}\n"))?;
    }
    Ok(())
}

/// Names of datasets and hosts: lowercase letters, digits, `_` and `-`.
pub fn check_name(name: &str) -> Result<()> {
    let ok = !name.is_empty()
        && name
            .chars()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_' || c == '-');
    if !ok {
        bail!("invalid name {name:?}: use lowercase letters, digits, '_' and '-'");
    }
    Ok(())
}

pub fn identifier(name: &str) -> bool {
    let mut bytes = name.bytes();
    matches!(bytes.next(), Some(b'a'..=b'z' | b'_'))
        && bytes.all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'_')
}

/// Valid dependency / definition key: `[a-z_][a-z0-9_]*` without reserved env var suffixes.
pub fn dependency_name(name: &str) -> bool {
    identifier(name)
        && !["_version", "_manifest", "_token"]
            .iter()
            .any(|suffix| name.ends_with(suffix))
}
