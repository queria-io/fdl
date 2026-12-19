//! Offline reader for versioned FDL release descriptors.
mod json;
mod metadata;

use anyhow::{Context, Result, ensure};
use cap_std::{ambient_authority, fs::Dir};
use percent_encoding::percent_decode_str;
use serde::Deserialize;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    collections::{HashMap, HashSet},
    path::Path,
    sync::LazyLock,
};
use url::Url;

const PROFILE: &str = "https://datapackage.org/profiles/2.0/datapackage.json";
static VALIDATOR: LazyLock<jsonschema::Validator> = LazyLock::new(|| {
    let schema = serde_json::from_str(include_str!("../schema/datapackage.json"))
        .expect("bundled schema JSON");
    jsonschema::validator_for(&schema).expect("bundled Data Package schema")
});

#[derive(Debug)]
pub struct Release {
    pub name: String,
    pub version: String,
    pub resources: Vec<Resource>,
    /// Digest of the original descriptor bytes, including whitespace.
    pub hash: String,
    /// Complete descriptor, including attribution, licenses and extensions.
    pub document: Value,
}

#[derive(Debug, Deserialize)]
pub struct Resource {
    pub name: String,
    /// Decoded path relative to the descriptor directory.
    pub path: String,
    pub hash: String,
    pub bytes: Option<u64>,
    pub schema: Schema,
}

#[derive(Debug, Deserialize)]
pub struct Schema {
    pub fields: Vec<Field>,
}

#[derive(Debug, Deserialize)]
pub struct Field {
    pub name: String,
    #[serde(rename = "type")]
    pub logical_type: String,
}

impl Release {
    /// Check the descriptor alone, without opening any referenced files.
    pub fn parse(bytes: &[u8]) -> Result<Self> {
        let doc = json::parse(bytes).context("invalid datapackage.json")?;
        ensure!(doc["$schema"] == PROFILE, "expected $schema {PROFILE}");
        VALIDATOR.validate(&doc).map_err(|e| {
            anyhow::anyhow!(
                "Data Package validation failed at {} (rule {})",
                e.instance_path,
                e.schema_path
            )
        })?;
        ensure!(
            doc.get("fdl:scripts").is_none(),
            "fdl:scripts is development-only"
        );
        let (name, version) = identity(&doc)?;
        if let Some(deps) = doc.get("fdl:dependencies") {
            dependencies(deps).context("invalid fdl:dependencies")?;
        }
        let entries = doc["resources"].as_array().context("missing resources")?;
        ensure!(!entries.is_empty(), "empty resources");
        let mut resources = Vec::new();
        let mut names = HashSet::new();
        let mut paths = HashSet::new();
        for (index, entry) in entries.iter().enumerate() {
            let resource =
                resource(entry).with_context(|| format!("invalid resources[{index}]"))?;
            ensure!(
                names.insert(resource.name.clone()),
                "duplicate resource name {}",
                resource.name
            );
            ensure!(
                paths.insert(resource.path.clone()),
                "duplicate resource path {}",
                resource.path
            );
            resources.push(resource);
        }
        Ok(Self {
            name: name.into(),
            version: version.into(),
            resources,
            hash: digest(bytes),
            document: doc,
        })
    }

    /// Also verify each local Iceberg metadata file, relative to this descriptor.
    pub fn open(path: impl AsRef<Path>) -> Result<Self> {
        let path = path.as_ref();
        let parent = path
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        let dir = Dir::open_ambient_dir(parent, ambient_authority())?;
        let bytes = dir
            .read(path.file_name().context("expected a descriptor file")?)
            .with_context(|| format!("reading {}", path.display()))?;
        let release = Self::parse(&bytes)?;
        for table in &release.resources {
            metadata::verify(&dir, table)
                .with_context(|| format!("{} ({})", table.name, table.path))?;
        }
        Ok(release)
    }
}

fn digest(bytes: &[u8]) -> String {
    format!("sha256:{:x}", Sha256::digest(bytes))
}

fn identifier(s: &str) -> bool {
    !s.is_empty()
        && !s.as_bytes()[0].is_ascii_digit()
        && s.bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
}

fn identity(value: &Value) -> Result<(&str, &str)> {
    let name = value["name"]
        .as_str()
        .filter(|s| identifier(s))
        .context("invalid dataset name")?;
    let version = value["version"]
        .as_str()
        .context("missing release version")?;
    ensure!(
        version
            .as_bytes()
            .first()
            .is_some_and(u8::is_ascii_alphanumeric)
            && version
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b)),
        "invalid release version"
    );
    Ok((name, version))
}

fn hash(value: &Value) -> Result<&str> {
    value["hash"]
        .as_str()
        .filter(|s| {
            s.strip_prefix("sha256:").is_some_and(|hex| {
                hex.len() == 64
                    && hex
                        .bytes()
                        .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
            })
        })
        .context("expected lowercase sha256 hash")
}

fn dependencies(value: &Value) -> Result<()> {
    let mut seen = HashMap::new();
    for (alias, dep) in value.as_object().context("expected an alias map")? {
        ensure!(identifier(alias), "invalid dependency alias");
        let (name, version) = identity(dep)?;
        let publisher = dep["publisher"]
            .as_str()
            .filter(|s| !s.trim().is_empty())
            .context("missing publisher")?;
        let raw = dep["descriptor"].as_str().context("missing descriptor")?;
        let url = Url::parse(raw)?;
        ensure!(
            raw.starts_with("https://")
                && !raw.chars().any(char::is_whitespace)
                && !raw.contains('\\')
                && url.scheme() == "https"
                && url.username().is_empty()
                && url.password().is_none()
                && url.query().is_none()
                && url.fragment().is_none()
                && !url.path().trim_end_matches('/').ends_with("/latest"),
            "expected a fixed HTTPS descriptor URL for {alias}"
        );
        let digest = hash(dep)?;
        if let Some(previous) = seen.insert((publisher, name, version), digest) {
            ensure!(previous == digest, "conflicting hashes for {alias}");
        }
    }
    Ok(())
}

fn resource(entry: &Value) -> Result<Resource> {
    ensure!(
        entry["type"] == "table" && entry["format"] == "iceberg",
        "expected an Iceberg table"
    );
    ensure!(
        entry.get("dialect").is_none() && entry.get("data").is_none(),
        "unexpected dialect or inline data"
    );
    hash(entry)?;
    ensure!(
        entry.get("bytes").is_none_or(Value::is_u64),
        "invalid bytes"
    );
    let mut table = Resource::deserialize(entry)?;
    ensure!(
        table
            .name
            .split_once('.')
            .is_some_and(|(s, t)| identifier(s) && identifier(t)),
        "expected schema.table"
    );
    table.path = relative_path(&table.path)?;
    let mut names = HashSet::new();
    ensure!(!table.schema.fields.is_empty(), "missing fields");
    for field in &table.schema.fields {
        ensure!(
            !field.name.trim().is_empty() && names.insert(&field.name),
            "empty or duplicate field name"
        );
        ensure!(!field.logical_type.is_empty(), "missing field type");
    }
    Ok(table)
}

fn relative_path(raw: &str) -> Result<String> {
    // Check each component before any filesystem or URL normalization.
    raw.split('/')
        .map(|part| {
            let decoded = percent_decode_str(part).decode_utf8()?;
            ensure!(
                !matches!(decoded.as_ref(), "" | "." | "..")
                    && !decoded.contains(['/', '\\', ':', '?', '#', '%'])
                    && !decoded.chars().any(char::is_control),
                "invalid relative resource path"
            );
            Ok(decoded.into_owned())
        })
        .collect::<Result<Vec<_>>>()
        .map(|parts| parts.join("/"))
}
