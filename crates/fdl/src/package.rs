//! The source datapackage.json, commits and their manifests.

use crate::fetch::{DATA_PATH, KEPT};
use crate::push::Host;
use crate::store::Store;
use anyhow::{Context, Result, bail};
use futures::{StreamExt, TryStreamExt};
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};

pub const SOURCE: &str = "datapackage.json";
pub const STATE_DIR: &str = ".fdl";
const PROFILE: &str = "https://fdl.queria.io/schemas/dataset/v1.json";
/// Commit manifests follow Data Package 2.0 but list data files only in
/// `fdl:files`, so they name FDL's own profile.
pub const MANIFEST_PROFILE: &str = "https://fdl.queria.io/profiles/2/datapackage.json";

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
        read_object(&self.commit_dir(id).join(SOURCE))
            .with_context(|| format!("commit {id} not found"))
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
            "name": name,
            "fdl:id": uuid::Uuid::now_v7().to_string(),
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

/// Names of datasets, tables and hosts: lowercase letters, digits, `_` and `-`.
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

/// Millisecond time encoded in a commit. This is also the Iceberg snapshot
/// ID and sequence number, independent of the order or destination of pushes.
pub fn commit_ms(id: &str) -> Result<i64> {
    let uuid = uuid::Uuid::parse_str(id)?;
    anyhow::ensure!(uuid.get_version_num() == 7, "expected a UUIDv7 commit ID");
    Ok((uuid.as_u128() >> 80) as i64)
}

// Separate CLI invocations have no shared UUID generator. Advance the logical
// clock on a tie or clock rollback, retaining the random bits of a fresh v7.
fn next_commit(parent: Option<&str>, now: uuid::Uuid) -> Result<String> {
    if let Some(parent) = parent {
        let next = commit_ms(parent)? as u64 + 1;
        anyhow::ensure!(next < 1 << 48, "UUIDv7 timestamp exhausted");
        if next > (now.as_u128() >> 80) as u64 {
            let ts = uuid::Timestamp::from_unix(
                uuid::NoContext,
                next / 1000,
                (next % 1000) as u32 * 1_000_000,
            );
            return Ok(uuid::Uuid::new_v7(ts).to_string());
        }
    }
    Ok(now.to_string())
}

pub fn identifier(name: &str) -> bool {
    let mut bytes = name.bytes();
    matches!(bytes.next(), Some(b'a'..=b'z' | b'_'))
        && bytes.all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'_')
}

/// Who made a commit, what changed and from which source.
pub struct Authorship {
    pub name: String,
    pub email: Option<String>,
    pub message: Option<String>,
    pub git_head: Option<String>,
}

/// The version that one part of a commit was taken from.
pub const BASE: &str = "fdl:base";

/// What a manifest says about the commit, not about its content.
pub const CIRCUMSTANCES: [&str; 9] = [
    "fdl:commit",
    "fdl:parent",
    "created",
    "fdl:author",
    "fdl:message",
    "fdl:gitHead",
    crate::restore::RESTORED,
    BASE,
    // It follows from the data, as profiles do.
    KEPT,
];

/// The part of the source that a commit takes. The other part stays that of the
/// latest version.
#[derive(Clone, Copy, PartialEq)]
pub enum Part {
    Data,
    Meta,
}

/// The commit ID and manifest of a version.
pub type Published = (String, Map<String, Value>);

/// `fdl commit`: freeze the source into an immutable manifest. `latest` is the
/// latest version, which a commit of one part needs. Without it, the commit
/// follows the last one made here.
/// Returns the new commit ID, or None when nothing changed since the
/// parent or that version. `host` has the data files that are not here.
pub async fn commit(
    project: &Project,
    part: Option<Part>,
    latest: Option<Published>,
    host: Option<&Host>,
    files: &dyn Fn(&Path) -> Result<FileInfo>,
    authorship: &dyn Fn() -> Result<Authorship>,
) -> Result<Option<String>> {
    let store = host.map(|host| &host.store);
    if part.is_some() && latest.is_none() {
        bail!("nothing is published: make the first commit without --data-only or --meta-only");
    }
    let published = latest.as_ref().map(|(_, manifest)| manifest);
    let tables = published.filter(|_| part == Some(Part::Meta));
    let checked = crate::descriptions::read(project, tables)?;
    if !checked.missing.is_empty() {
        bail!(
            "{}\nimport the data with `fdl add`, or commit the descriptions alone with --meta-only",
            checked.missing.join("\n")
        );
    }
    let documents = crate::documents::store(project, &checked.documents)?;
    let mut manifest = checked.manifest()?;
    if !manifest.contains_key("fdl:id") {
        bail!(
            "{SOURCE} has no \"fdl:id\": add \"fdl:id\": \"{}\" once and keep it; table UUIDs derive from it",
            uuid::Uuid::now_v7()
        );
    }
    if published.is_some_and(|published| published.get("fdl:id") != manifest.get("fdl:id")) {
        bail!("the latest version has another \"fdl:id\" than {SOURCE}");
    }
    let resources = manifest
        .get_mut("resources")
        .and_then(Value::as_array_mut)
        .context("datapackage.json has no resources array")?;
    if resources.is_empty() {
        bail!("nothing to commit: add a table first");
    }
    for resource in resources.iter_mut() {
        let resource = resource
            .as_object_mut()
            .context("resource must be an object")?;
        if resource.contains_key("fdl:files") {
            continue;
        }
        let mut entries = Vec::new();
        for path in paths(resource)? {
            let info = files(&project.root.join(&path))?;
            entries.push(json!({
                "path": path,
                "bytes": info.bytes,
                "hash": format!("sha256:{}", info.sha256),
                "rows": info.rows,
            }));
        }
        resource.insert("fdl:files".into(), Value::Array(entries));
    }
    // Data files are listed once, in `fdl:files`: a resource has no `path`.
    for resource in resources.iter_mut().filter_map(Value::as_object_mut) {
        resource.remove("path");
    }
    resources.extend(documents);
    if part == Some(Part::Data)
        && let Some(published) = published
    {
        manifest = crate::restore::with_descriptions(manifest, published)?;
    }
    crate::upstream::attach(project, &mut manifest, part, published)?;
    manifest.insert("$schema".into(), json!(MANIFEST_PROFILE));
    let base = latest.as_ref().filter(|_| part.is_some());
    let base = base.map(|(id, _)| id.clone());
    let mut parent = project.head()?;
    let mut head = match &parent {
        Some(id) if latest.is_none() || project.commit_dir(id).exists() => {
            Some(project.commit_manifest(id)?)
        }
        _ => None,
    };
    let previous = match latest {
        Some((id, manifest)) => {
            // UUIDv7 sorts by time. The new commit must come after both.
            parent = parent.max(Some(id));
            Some(manifest)
        }
        None => head.take(),
    };
    // What earlier commits found out about the same data holds for this one.
    let earlier: Vec<_> = previous.iter().chain(&head).collect();
    let known = known(&earlier);
    // The catalog may hold other rows than the published files.
    let ducklake = match part {
        Some(Part::Meta) => None,
        _ => crate::ducklake::catalog(project)?,
    };
    let resources = manifest["resources"].as_array_mut().unwrap();
    let mut sources = crate::profile::Sources::new(project, ducklake.as_ref(), store);
    crate::assets::attach(project, resources, &earlier, part, &mut sources)?;
    let unknown = add_hashes(
        project,
        manifest["resources"].as_array_mut().unwrap(),
        known.as_ref(),
        store,
    )
    .await?;
    let mut kept = None;
    if let Some(previous) = &previous
        && content(previous) == content(&manifest)
    {
        let entry = previous.get(KEPT);
        // An earlier FDL kept no catalog, or one that does not open by its URL.
        if part == Some(Part::Meta) || entry.is_some_and(|k| k.get(DATA_PATH).is_some()) {
            return Ok(None);
        }
        kept = crate::fetch::keep(project, host)?;
        let gains = |kept: &Value| entry.is_none() || kept.get(DATA_PATH).is_some();
        if !kept.as_ref().is_some_and(gains) {
            return Ok(None);
        }
    }
    if unknown > 0 {
        eprintln!(
            "warning: {unknown} data files are not in the dataset directory: committed without a hash. Name the host that has them with --to"
        );
    }
    // Asked for only when there is something to commit, as Git does.
    let authorship = authorship()?;
    let kept = match part {
        Some(Part::Meta) => previous.as_ref().and_then(|p| p.get(KEPT).cloned()),
        _ if kept.is_some() => kept,
        _ => crate::fetch::keep(project, host)?,
    };
    if let Some(previous) = &previous {
        for loss in crate::diff::losses(previous, &manifest)? {
            eprintln!("warning: {loss}");
        }
    }
    let resources = manifest["resources"].as_array_mut().unwrap();
    crate::keys::check(resources, known.as_ref(), &mut sources)?;
    crate::profile::attach(project, resources, known.as_ref(), &mut sources)?;
    for key in CIRCUMSTANCES {
        manifest.remove(key);
    }
    if let Some(base) = base {
        manifest.insert(BASE.into(), json!(base));
    }
    if let Some(kept) = kept {
        manifest.insert(KEPT.into(), kept);
    }
    // On stderr, since scripts read the commit ID from stdout.
    match &previous {
        Some(previous) => {
            let changes = crate::diff::compare(previous, &manifest)?;
            for change in changes.iter().take(SHOWN) {
                eprintln!("{change}");
            }
            if changes.len() > SHOWN {
                eprintln!("and {} more changes", changes.len() - SHOWN);
            }
        }
        None => match self::tables(&manifest)?.len() {
            1 => eprintln!("first commit: 1 table"),
            count => eprintln!("first commit: {count} tables"),
        },
    }
    record(project, manifest, parent, authorship).map(Some)
}

/// How many changes a commit prints.
const SHOWN: usize = 20;

/// Data files never change, so a file of the previous commit keeps its hash.
/// Returns how many files are neither there nor in the dataset directory.
async fn add_hashes(
    project: &Project,
    resources: &mut [Value],
    previous: Option<&Map<String, Value>>,
    store: Option<&Store>,
) -> Result<usize> {
    let known = previous.map(hashes).transpose()?.unwrap_or_default();
    // Path and size.
    let mut stored = Vec::new();
    let mut add = |file: &mut Value| -> Result<()> {
        if file.get("hash").is_some() {
            return Ok(());
        }
        let path = file["path"].as_str().context("file without path")?;
        let local = project.root.join(path);
        if let Some(hash) = known.get(path) {
            file["hash"] = json!(hash);
        } else if local.is_file() {
            file["hash"] = json!(format!("sha256:{}", sha256_file(&local)?));
        } else {
            stored.push((path.to_owned(), file["bytes"].as_u64()));
        }
        Ok(())
    };
    for_each_file(resources, &mut add)?;
    let Some(store) = store else {
        return Ok(stored.len());
    };
    let read = stored.iter().map(async |(path, bytes)| {
        // The hash of a file that is still being written would stay with the dataset.
        if let Some(bytes) = bytes
            && store.matches(path, None, *bytes).await? == Some(false)
        {
            bail!("{path} on the host has another size than the DuckLake catalog says");
        }
        let hash = store.hash(path).await?;
        anyhow::Ok(hash.map(|hash| (path.clone(), hash)))
    });
    let read: Vec<_> = futures::stream::iter(read)
        .buffered(4)
        .try_collect()
        .await?;
    let read: HashMap<_, _> = read.into_iter().flatten().collect();
    for_each_file(resources, &mut |file| {
        if let Some(hash) = file["path"].as_str().and_then(|path| read.get(path)) {
            file["hash"] = json!(hash);
        }
        Ok(())
    })?;
    Ok(stored.len() - read.len())
}

/// Data files and the files that list their deleted rows.
fn for_each_file(
    resources: &mut [Value],
    act: &mut dyn FnMut(&mut Value) -> Result<()>,
) -> Result<()> {
    let files = resources.iter_mut().filter_map(|r| r.get_mut("fdl:files"));
    for file in files.filter_map(Value::as_array_mut).flatten() {
        act(file)?;
        if let Some(deletes) = file.get_mut("deletes") {
            act(deletes)?;
        }
    }
    Ok(())
}

/// The hashes of the files that a commit refers to, by path.
pub fn hashes(manifest: &Map<String, Value>) -> Result<HashMap<String, String>> {
    let mut out = HashMap::new();
    for document in documents(manifest)? {
        if let (Some(path), Some(hash)) = (document["path"].as_str(), document["hash"].as_str()) {
            out.insert(path.to_owned(), hash.to_owned());
        }
    }
    for resource in tables(manifest)? {
        let files = resource.get("fdl:files").and_then(Value::as_array);
        let files = files.into_iter().flatten();
        let files = files.flat_map(|file| std::iter::once(file).chain(file.get("deletes")));
        let profile = resource.get(crate::profile::PROFILE);
        for file in files.chain(profile) {
            if let (Some(path), Some(hash)) = (file["path"].as_str(), file["hash"].as_str()) {
                out.insert(path.to_owned(), hash.to_owned());
            }
        }
    }
    let kept = manifest.get(KEPT);
    if let Some((path, hash)) = kept.and_then(|k| k["path"].as_str().zip(k["hash"].as_str())) {
        out.insert(path.to_owned(), hash.to_owned());
    }
    Ok(out)
}

/// The resources of the latest version, then those of the last commit, which
/// may be newer and not published.
fn known(earlier: &[&Map<String, Value>]) -> Option<Map<String, Value>> {
    let mut known = (*earlier.first()?).clone();
    if let Some(resources) = known.get_mut("resources").and_then(Value::as_array_mut) {
        for more in &earlier[1..] {
            let more = more.get("resources").and_then(Value::as_array);
            resources.extend(more.into_iter().flatten().cloned());
        }
    }
    Some(known)
}

/// Write a commit with the content of `manifest` and make it the latest one.
pub fn record(
    project: &Project,
    mut manifest: Map<String, Value>,
    parent: Option<String>,
    authorship: Authorship,
) -> Result<String> {
    if let Some(parent) = &parent {
        manifest.insert("fdl:parent".into(), json!(parent));
    }
    let mut author = json!({ "name": authorship.name });
    if let Some(email) = authorship.email {
        author["email"] = json!(email);
    }
    manifest.insert("fdl:author".into(), author);
    if let Some(message) = authorship.message {
        manifest.insert("fdl:message".into(), json!(message));
    }
    if let Some(head) = authorship.git_head {
        manifest.insert("fdl:gitHead".into(), json!(head));
    }
    let id = next_commit(parent.as_deref(), uuid::Uuid::now_v7())?;
    manifest.insert("fdl:commit".into(), json!(id));
    manifest.insert("created".into(), json!(now_rfc3339()));
    let dir = project.commit_dir(&id);
    fs::create_dir_all(&dir)?;
    crate::fetch::settle(project, &mut manifest, &id)?;
    let manifest = Value::Object(manifest);
    crate::descriptions::check_manifest(&manifest)?;
    write_json(&dir.join(SOURCE), &manifest)?;
    fs::write(project.root.join(STATE_DIR).join("HEAD"), format!("{id}\n"))?;
    Ok(id)
}

/// The manifest without the properties that every commit changes.
fn content(manifest: &Map<String, Value>) -> Map<String, Value> {
    let mut m = manifest.clone();
    for key in CIRCUMSTANCES {
        m.remove(key);
    }
    let upstreams = crate::upstream::identities(manifest);
    m.insert(crate::upstream::UPSTREAMS.into(), json!(upstreams));
    // Profiles follow from the data, a check from where it runs, and compiled SQL
    // may name the time or place of the build.
    if let Some(resources) = m.get_mut("resources").and_then(Value::as_array_mut) {
        for resource in resources.iter_mut().filter_map(Value::as_object_mut) {
            resource.remove(crate::profile::PROFILE);
            resource.remove(crate::keys::UNCHECKED);
            resource.remove(crate::upstream::SQL);
        }
    }
    m
}

pub struct FileInfo {
    pub bytes: u64,
    pub sha256: String,
    pub rows: u64,
}

pub fn sha256_file(path: &Path) -> Result<String> {
    let mut hasher = Sha256::new();
    let mut file =
        fs::File::open(path).with_context(|| format!("cannot open {}", path.display()))?;
    std::io::copy(&mut file, &mut hasher)?;
    Ok(hex::encode(hasher.finalize()))
}

/// Relative data paths of a resource. A single path is also accepted.
pub fn paths(resource: &Map<String, Value>) -> Result<Vec<String>> {
    let list = match resource.get("path") {
        Some(Value::String(s)) => vec![s.clone()],
        Some(Value::Array(a)) => a
            .iter()
            .map(|v| {
                v.as_str()
                    .map(str::to_string)
                    .context("path entries must be strings")
            })
            .collect::<Result<_>>()?,
        _ => bail!("resource {:?} has no path", resource.get("name")),
    };
    for p in &list {
        if p.contains("://") || p.starts_with('/') || p.split('/').any(|s| s == "..") {
            bail!("path {p:?} must be relative to the dataset root");
        }
    }
    Ok(list)
}

/// The resources with data.
pub fn tables(manifest: &Map<String, Value>) -> Result<Vec<Map<String, Value>>> {
    let mut resources = resources(manifest)?;
    resources.retain(|r| !is_document(r));
    Ok(resources)
}

/// The resources that are files: documents and the assets of tables.
pub fn documents(manifest: &Map<String, Value>) -> Result<Vec<Map<String, Value>>> {
    let mut resources = resources(manifest)?;
    resources.retain(is_document);
    Ok(resources)
}

/// Tables list their files in `fdl:files`.
pub fn is_document(resource: &Map<String, Value>) -> bool {
    resource.contains_key("path")
}

fn resources(manifest: &Map<String, Value>) -> Result<Vec<Map<String, Value>>> {
    manifest
        .get("resources")
        .and_then(Value::as_array)
        .context("manifest has no resources")?
        .iter()
        .map(|r| r.as_object().cloned().context("resource must be an object"))
        .collect()
}

pub fn read_object(path: &Path) -> Result<Map<String, Value>> {
    let text =
        fs::read_to_string(path).with_context(|| format!("cannot read {}", path.display()))?;
    match serde_json::from_str(&text)
        .with_context(|| format!("invalid JSON in {}", path.display()))?
    {
        Value::Object(m) => Ok(m),
        _ => bail!("{} must contain a JSON object", path.display()),
    }
}

/// Write JSON through a temporary file so readers never see a partial file.
pub fn write_json(path: &Path, value: &Value) -> Result<()> {
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir)?;
    }
    let tmp = path.with_extension("json.tmp");
    fs::write(&tmp, serde_json::to_string_pretty(value)? + "\n")?;
    fs::rename(&tmp, path)?;
    Ok(())
}

pub fn now_rfc3339() -> String {
    // Seconds precision in UTC without pulling in a date crate.
    let secs = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    let (days, rem) = (secs.div_euclid(86_400), secs.rem_euclid(86_400));
    let (y, m, d) = civil_from_days(days);
    format!(
        "{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}Z",
        rem / 3600,
        rem % 3600 / 60,
        rem % 60
    )
}

// Howard Hinnant's days-to-civil algorithm.
fn civil_from_days(z: i64) -> (i64, u32, u32) {
    let z = z + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    (yoe + era * 400 + i64::from(m <= 2), m, d)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn commit_clock_advances_on_ties_and_rollback() {
        let now = uuid::Uuid::now_v7();
        let first = next_commit(None, now).unwrap();
        let second = next_commit(Some(&first), now).unwrap();
        let third = next_commit(Some(&second), now).unwrap();
        assert!(commit_ms(&first).unwrap() < commit_ms(&second).unwrap());
        assert!(commit_ms(&second).unwrap() < commit_ms(&third).unwrap());
    }

    #[test]
    fn civil_dates() {
        assert_eq!(civil_from_days(0), (1970, 1, 1));
        assert_eq!(civil_from_days(20_807), (2026, 12, 20));
    }

    #[test]
    fn rejects_absolute_and_parent_paths() {
        for p in ["/a.parquet", "../a.parquet", "https://x/a.parquet"] {
            let r = json!({"name": "t", "path": [p]});
            assert!(paths(r.as_object().unwrap()).is_err(), "{p}");
        }
    }
}
