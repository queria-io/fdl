//! FDL reader rules. All I/O and lock persistence belong to the caller.
use chrono::NaiveDateTime;
use semver::{Comparator, Version, VersionReq};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::HashSet;
use uuid::Uuid;

pub type Result<T> = std::result::Result<T, &'static str>;

pub fn version(s: &str) -> Result<Version> {
    let v = Version::parse(s).map_err(|_| "invalid version name")?;
    if !v.pre.is_empty()
        || !v.build.is_empty()
        || v.major.max(v.minor).max(v.patch) > 9_007_199_254_740_991
    {
        return Err("invalid version name: expected a portable stable version");
    }
    Ok(v)
}

/// A bare FDL version is exact. Only ASCII spaces next to commas are allowed.
pub fn requirement(s: &str) -> Result<VersionReq> {
    if s == "*" {
        return Ok(VersionReq::STAR);
    }
    if s.trim_matches(' ') != s {
        return Err("invalid requirement");
    }
    let mut comparators = Vec::new();
    for part in s.split(',') {
        let t = part.trim_matches(' ');
        let op = [">=", "<=", ">", "<", "=", "^", "~"]
            .into_iter()
            .find(|op| t.starts_with(op))
            .unwrap_or("");
        if s.contains(',') && matches!(op, "" | "^" | "~") {
            return Err("invalid comparator");
        }
        let number = &t[op.len()..];
        version(number)?;
        let op = if op.is_empty() { "=" } else { op };
        comparators
            .push(Comparator::parse(&format!("{op}{number}")).map_err(|_| "invalid requirement")?);
    }
    Ok(VersionReq { comparators })
}

pub fn timestamp(value: &str) -> Result<()> {
    let format = "%Y-%m-%dT%H:%M:%SZ";
    let time = NaiveDateTime::parse_from_str(value, format).map_err(|_| "invalid timestamp")?;
    if time.format(format).to_string() != value
        || value.ends_with(":60Z")
        || value.starts_with("0000")
    {
        return Err("invalid timestamp");
    }
    Ok(())
}

fn text<'a>(o: &'a Value, k: &str) -> Result<&'a str> {
    o[k].as_str()
        .filter(|s| !s.is_empty())
        .ok_or("required string missing")
}

fn dataset_id(value: &Value) -> Result<()> {
    let id = value.as_str().ok_or("invalid dataset id")?;
    if Uuid::parse_str(id)
        .map_err(|_| "invalid dataset id")?
        .to_string()
        != id
    {
        return Err("invalid dataset id");
    }
    Ok(())
}

pub fn validate_index(bytes: &[u8]) -> Result<()> {
    let index: Value = serde_json::from_slice(bytes).map_err(|_| "invalid version list")?;
    let rows = index["resources"]
        .as_array()
        .ok_or("version list has no resources")?;
    let legacy_count = rows
        .iter()
        .filter(|row| row.get("fdl:version").is_some())
        .count();
    let old_only = legacy_count > 0 && legacy_count == rows.len();
    if !old_only || index.get("id").is_some() {
        dataset_id(&index["id"])?;
    }
    text(&index, "name")?;
    if legacy_count > 0
        && !old_only
        && (index["$schema"] != "https://fdl.queria.io/schemas/v2/catalog.json"
            || index["profile"] != "data-package-catalog")
    {
        return Err("mixed version list requires the FDL catalog schema and profile");
    }
    let mut highest_old: Option<u64> = None;
    let mut previous = None;
    let mut seen = HashSet::new();
    let mut commits = HashSet::new();
    for e in rows {
        let legacy = e.get("fdl:version").is_some();
        let raw = text(e, if legacy { "fdl:version" } else { "name" })?;
        if legacy && e.get("name").is_some() && e["name"] != raw {
            return Err("name and fdl:version disagree");
        }
        if e.get("fdl:expiring").is_some() {
            return Err("unsupported version property fdl:expiring");
        }
        let withdrawn = e.get("fdl:withdrawn").is_some();
        if withdrawn
            && (!legacy
                || e.get("fdl:expired").is_some()
                || e["fdl:withdrawn"]
                    .as_str()
                    .is_none_or(|s| s.trim().is_empty()))
        {
            return Err("invalid fdl:withdrawn");
        }
        let v = version(raw)?;
        let commit = text(e, "fdl:commit")?;
        let uuid = Uuid::parse_str(commit).map_err(|_| "invalid commit ID")?;
        if uuid.get_version_num() != 7 || uuid.get_variant() != uuid::Variant::RFC4122 {
            return Err("expected a UUIDv7 commit ID");
        }
        if uuid.to_string() != commit {
            return Err("noncanonical commit ID");
        }
        if !seen.insert(raw) || !commits.insert(commit) {
            return Err("duplicate version or commit in version list");
        }
        if legacy {
            if previous.is_some() {
                return Err("legacy fdl:version after a modern release");
            }
            highest_old = Some(v.major.max(highest_old.unwrap_or(0)));
        } else {
            if previous.is_none() && highest_old.is_some_and(|n| v != Version::new(n + 1, 0, 0)) {
                return Err("first modern release must be the next major version");
            }
            if previous.as_ref().is_some_and(|last| &v <= last) {
                return Err("release numbers must increase");
            }
            previous = Some(v);
        }
        if e.get("fdl:catalog").is_some()
            && (!legacy || e["fdl:catalog"] != format!("catalog/{commit}/"))
        {
            return Err("invalid fdl:catalog");
        }
        if e["path"] != format!("datapackage-{commit}.json")
            && !(legacy && e["path"] == format!("commits/{commit}.json"))
        {
            return Err("unsupported manifest path");
        }
        for k in ["fdl:published", "fdl:expired"] {
            if e.get(k).is_some() {
                timestamp(text(e, k)?)?
            }
        }
        if (!withdrawn && e.get("fdl:expired").is_none()) || e.get("hash").is_some() {
            let h = e["hash"]
                .as_str()
                .and_then(|s| s.strip_prefix("sha256:"))
                .ok_or("invalid hash for version")?;
            if h.len() != 64
                || !h
                    .bytes()
                    .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
            {
                return Err("invalid hash for version");
            }
        }
    }
    Ok(())
}

/// Choose from an already validated listing; positions are relative to the supplied slice.
pub struct Release<'a> {
    pub number: &'a str,
    pub commit: &'a str,
    pub expired: bool,
}
pub enum Selector<'a> {
    Find(&'a str),
    Matching(&'a str, Option<&'a str>),
}
pub fn select(rows: &[Release], selector: Selector) -> Result<usize> {
    let (req, pinned) = match selector {
        Selector::Find("latest") => (VersionReq::STAR, None),
        Selector::Find(key) => {
            let (i, r) = rows
                .iter()
                .enumerate()
                .find(|(_, r)| r.number == key || r.commit == key)
                .ok_or("no version")?;
            return if r.expired {
                Err("version was expired")
            } else {
                Ok(i)
            };
        }
        Selector::Matching(s, pin) => (requirement(s)?, pin),
    };
    let mut best: Option<(Version, usize)> = None;
    for (i, r) in rows.iter().enumerate() {
        if r.expired {
            continue;
        }
        let v = version(r.number)?;
        if !req.matches(&v) {
            continue;
        }
        if pinned == Some(r.number) {
            return Ok(i);
        }
        if best.as_ref().is_none_or(|(prev, _)| v > *prev) {
            best = Some((v, i))
        }
    }
    let (highest, index) = best.ok_or("no active version")?;
    if let Some(pin) = pinned {
        if highest < version(pin)? {
            return Err("refusing downgrade; specify an exact version");
        }
        return Err("locked version unavailable");
    }
    Ok(index)
}

pub struct Expected<'a> {
    pub digest: &'a str,
    pub commit: &'a str,
    pub id: Option<&'a str>,
    pub name: Option<&'a str>,
}

/// Hash the exact bytes before inspecting the descriptor.
pub fn validate_manifest(data: &[u8], expected: Option<Expected>) -> Result<()> {
    validate_descriptor(data, expected, false)
}

/// Only a legacy listing with a pinned digest may opt into the old vocabulary.
pub fn validate_descriptor(data: &[u8], expected: Option<Expected>, legacy: bool) -> Result<()> {
    if legacy && expected.is_none() {
        return Err("unverified legacy manifest");
    }
    if let Some(ref e) = expected {
        if e.digest != format!("sha256:{:x}", Sha256::digest(data)) {
            return Err("SHA-256 mismatch");
        }
    }
    let m: Value = serde_json::from_slice(data).map_err(|_| "invalid manifest JSON")?;
    if !m.is_object() {
        return Err("manifest must be a JSON object");
    }
    let mut identity = &m["id"];
    if legacy {
        if ["fdl:withdrawn", "fdl:expired", "fdl:expiring"]
            .iter()
            .any(|k| m.get(k).is_some())
        {
            return Err("invalid legacy manifest");
        }
        identity = m.get("id").unwrap_or(&m["fdl:id"]);
        dataset_id(identity)?;
        if m.get("fdl:id").is_some_and(|id| id != identity) {
            return Err("legacy dataset id mismatch");
        }
    } else if [
        "fdl:withdrawn",
        "fdl:id",
        "fdl:files",
        "fdl:ducklakeCatalog",
        "fdl:dependencies",
        "fdl:definitions",
        "fdl:upstreams",
        "fdl:parent",
        "fdl:base",
    ]
    .iter()
    .any(|k| m.get(k).is_some())
    {
        return Err("unsupported legacy manifest");
    }
    for r in m["resources"]
        .as_array()
        .ok_or("manifest has no resources")?
    {
        if !r.is_object() {
            return Err("resource must be an object");
        }
        if legacy {
            if (r["type"] == "table" || r.get("fdl:files").is_some())
                && !r["fdl:files"]
                    .as_array()
                    .is_some_and(|files| files.iter().all(Value::is_object))
            {
                return Err("legacy table requires fdl:files");
            }
        } else if r.get("fdl:files").is_some()
            || r.get("fdl:sourcePath").is_some()
            || (r["type"] == "table" && r.get("path").is_some())
        {
            return Err("unsupported legacy resource");
        }
    }
    if let Some(e) = expected {
        if m["fdl:commit"] != e.commit {
            return Err("commit mismatch");
        }
        if e.id.is_some_and(|id| identity != id) {
            return Err("dataset id mismatch between version list and manifest");
        }
        if e.name.is_some_and(|name| m["name"] != name) {
            return Err("dataset name mismatch between version list and manifest");
        }
    }
    Ok(())
}
