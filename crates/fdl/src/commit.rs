//! `fdl commit`: freeze the source into an immutable manifest.

use crate::disk::{sha256_file, write_json};
use crate::host::Host;
use crate::manifest::{
    BASE, CIRCUMSTANCES, DATA_PATH, DEFINITIONS, DEPENDENCIES, KEPT, MANIFEST_SCHEMA, Part,
    Published, commit_ms, dataset_id, hashes, is_document, now_rfc3339, paths,
};
use crate::project::{Project, SOURCE, STATE_DIR};
use anyhow::{Context, Result, bail};
use futures::{StreamExt, TryStreamExt};
use serde_json::{Map, Value, json};
use std::collections::HashMap;
use std::fs;
use std::path::Path;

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

/// Who made a commit, what changed and from which source.
pub struct Authorship {
    pub name: String,
    pub email: Option<String>,
    pub message: Option<String>,
    pub git_head: Option<String>,
}

/// What the next commit would hold, before its keys and values are read.
struct Draft {
    manifest: Map<String, Value>,
    /// The manifest that the changes are relative to.
    previous: Option<Map<String, Value>>,
    parent: Option<String>,
    /// The version that one part was taken from.
    base: Option<String>,
    known: Option<Map<String, Value>>,
    /// How many files have no hash.
    unknown: usize,
}

impl Draft {
    fn is_unchanged(&self) -> bool {
        { self.previous.as_ref() }.is_some_and(|p| content(p) == content(&self.manifest))
    }

    /// A line for each change, or one about the first commit.
    fn changes(&self) -> Result<Vec<String>> {
        Ok(match &self.previous {
            Some(previous) => {
                let changes = crate::diff::compare(previous, &self.manifest)?;
                let more = changes.len().saturating_sub(SHOWN);
                { changes.iter().take(SHOWN).map(ToString::to_string) }
                    .chain((more > 0).then(|| format!("and {more} more changes")))
                    .collect()
            }
            None => match crate::manifest::tables(&self.manifest)?.len() {
                1 => vec!["first commit: 1 table".into()],
                count => vec![format!("first commit: {count} tables")],
            },
        })
    }
}

/// The changes since the last commit, or since `latest` if it is given. Empty if
/// there is nothing to commit.
pub async fn uncommitted(
    project: &Project,
    latest: Option<Published>,
    host: Option<&Host>,
    files: &dyn Fn(&Path, &[Value]) -> Result<FileInfo>,
) -> Result<Vec<String>> {
    let ducklake = crate::ducklake::catalog(project)?;
    let store = host.map(|host| &host.store);
    let mut sources = crate::profile::Sources::new(project, ducklake.as_ref(), store);
    let draft = draft(project, None, latest, host, files, &mut sources).await?;
    if draft.is_unchanged() {
        return Ok(Vec::new());
    }
    draft.changes()
}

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
    files: &dyn Fn(&Path, &[Value]) -> Result<FileInfo>,
    authorship: &dyn Fn() -> Result<Authorship>,
) -> Result<Option<String>> {
    // The catalog may hold other rows than the published files.
    let ducklake = match part {
        Some(Part::Meta) => None,
        _ => crate::ducklake::catalog(project)?,
    };
    let store = host.map(|host| &host.store);
    let mut sources = crate::profile::Sources::new(project, ducklake.as_ref(), store);
    let mut draft = draft(project, part, latest, host, files, &mut sources).await?;
    let mut kept = None;
    if draft.is_unchanged() {
        let entry = draft.previous.as_ref().and_then(|p| p.get(KEPT));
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
    if draft.unknown > 0 {
        eprintln!(
            "warning: {} data files are not in the dataset directory: committed without a hash. Name the host that has them with --to",
            draft.unknown
        );
    }
    // Asked for only when there is something to commit, as Git does.
    let authorship = authorship()?;
    let kept = match part {
        Some(Part::Meta) => { draft.previous.as_ref() }.and_then(|p| p.get(KEPT).cloned()),
        _ if kept.is_some() => kept,
        _ => crate::fetch::keep(project, host)?,
    };
    if let Some(previous) = &draft.previous {
        for loss in crate::diff::losses(previous, &draft.manifest)? {
            eprintln!("warning: {loss}");
        }
    }
    let known = draft.known.as_ref();
    let resources = draft.manifest["resources"].as_array_mut().unwrap();
    // A foreign key must have held for both tables in the same commit.
    // `known` combines independent snapshots only for per-file and profile reuse.
    crate::keys::check(resources, draft.previous.as_ref(), &mut sources).await?;
    crate::profile::attach(project, resources, known, &mut sources).await?;
    for key in CIRCUMSTANCES {
        draft.manifest.remove(key);
    }
    if let Some(base) = draft.base.take() {
        draft.manifest.insert(BASE.into(), json!(base));
    }
    if let Some(kept) = kept {
        draft.manifest.insert(KEPT.into(), kept);
    }
    // On stderr, since scripts read the commit ID from stdout.
    for line in draft.changes()? {
        eprintln!("{line}");
    }
    record(project, draft.manifest, draft.parent, authorship).map(Some)
}

async fn draft(
    project: &Project,
    part: Option<Part>,
    latest: Option<Published>,
    host: Option<&Host>,
    files: &dyn Fn(&Path, &[Value]) -> Result<FileInfo>,
    sources: &mut crate::profile::Sources<'_>,
) -> Result<Draft> {
    if part.is_some() && latest.is_none() {
        bail!("nothing is published: make the first commit without --data-only or --meta-only");
    }
    let published = latest.as_ref().map(|(_, manifest)| manifest);
    let tables = published.filter(|_| part == Some(Part::Meta));
    let checked = crate::descriptions::read(project, tables)?;
    if !checked.missing.is_empty() {
        bail!(
            "{}\nimport the data with `fdl table add`, or commit the descriptions alone with --meta-only",
            checked.missing.join("\n")
        );
    }
    let documents = crate::documents::store(project, &checked.documents)?;
    let mut manifest = checked.manifest()?;
    if dataset_id(&manifest).is_none() {
        bail!(
            "{SOURCE} has no \"id\": add \"id\": \"{}\" once and keep it; table UUIDs derive from it",
            uuid::Uuid::now_v7()
        );
    }
    if published.is_some_and(|published| dataset_id(published) != dataset_id(&manifest)) {
        bail!("the latest version has another dataset id than {SOURCE}");
    }
    let resources = manifest
        .get_mut("resources")
        .and_then(Value::as_array_mut)
        .context("datapackage.json has no resources array")?;
    for resource in resources.iter_mut() {
        let resource = resource
            .as_object_mut()
            .context("resource must be an object")?;
        if resource.contains_key("fdl:files") {
            continue;
        }
        let fields = resource["schema"]["fields"]
            .as_array()
            .map_or(&[][..], Vec::as_slice)
            .to_vec();
        let mut entries = Vec::new();
        for path in paths(resource)? {
            let info = files(&project.root.join(&path), &fields)?;
            let mut entry = json!({
                "path": path,
                "bytes": info.bytes,
                "hash": format!("sha256:{}", info.sha256),
                "rows": info.rows,
            });
            if !info.lower.is_empty() {
                entry["lower"] = Value::Object(info.lower);
            }
            if !info.upper.is_empty() {
                entry["upper"] = Value::Object(info.upper);
            }
            if !info.nulls.is_empty() {
                entry["nulls"] = Value::Object(info.nulls);
            }
            entries.push(entry);
        }
        resource.insert("fdl:files".into(), Value::Array(entries));
    }
    // Clear source `path` before computing safe Data Package `path` below.
    for resource in resources.iter_mut().filter_map(Value::as_object_mut) {
        resource.shift_remove("path");
    }
    resources.extend(documents);
    if part == Some(Part::Data)
        && let Some(published) = published
    {
        manifest = crate::parts::with_descriptions(manifest, published)?;
    }
    crate::upstream::attach(project, &mut manifest, part, published)?;
    manifest.insert("$schema".into(), json!(MANIFEST_SCHEMA));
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
    let resources = manifest["resources"].as_array_mut().unwrap();
    // Emit Data Package 2.0 `path` on tables only when safe for direct Parquet readers.
    attach_safe_paths(project, resources, known.as_ref());
    if let Some(known) = &known {
        keep_decimal_bounds(resources, known);
    }
    crate::assets::attach(project, resources, &earlier, part, sources).await?;
    let unknown = add_hashes(
        project,
        manifest["resources"].as_array_mut().unwrap(),
        known.as_ref(),
        host,
    )
    .await?;
    Ok(Draft {
        manifest,
        previous,
        parent,
        base,
        known,
        unknown,
    })
}

/// Emit `resources[].path` on table resources only when:
/// 1. The table has at least one data file and no delete files.
/// 2. Every Parquet file's physical schema matches the table's current logical schema.
fn attach_safe_paths(
    project: &Project,
    resources: &mut [Value],
    known: Option<&Map<String, Value>>,
) {
    let known_tables = known
        .and_then(|k| k.get("resources"))
        .and_then(Value::as_array)
        .map_or(&[][..], Vec::as_slice);
    for resource in resources.iter_mut() {
        let Some(obj) = resource.as_object_mut() else {
            continue;
        };
        if is_document(obj) {
            continue;
        }
        obj.shift_remove("path");
        let Some(files) = obj.get("fdl:files").and_then(Value::as_array) else {
            continue;
        };
        if files.is_empty() || files.iter().any(|f| f.get("deletes").is_some()) {
            continue;
        }
        let Some(fields) = obj
            .get("schema")
            .and_then(|s| s.get("fields"))
            .and_then(Value::as_array)
        else {
            continue;
        };
        let mut all_paths = Vec::with_capacity(files.len());
        let mut all_local = true;
        let mut safe = true;
        for f in files {
            let Some(rel) = f["path"].as_str() else {
                safe = false;
                break;
            };
            all_paths.push(json!(rel));
            let local = project.root.join(rel);
            if local.is_file() {
                if !crate::bounds::parquet_matches_schema(&local, fields) {
                    safe = false;
                    break;
                }
            } else {
                all_local = false;
            }
        }
        if !safe {
            continue;
        }
        if !all_local {
            // Preserve previously verified `path` when data files and logical schema are unchanged.
            let name = obj["name"].as_str().unwrap_or_default();
            let cur_val = Value::Object(obj.clone());
            let verified_before = known_tables.iter().any(|prev| {
                prev["name"] == name
                    && prev.get("path").is_some()
                    && crate::profile::data(prev) == crate::profile::data(&cur_val)
            });
            if !verified_before {
                continue;
            }
        }
        obj.insert("path".into(), Value::Array(all_paths));
    }
}

/// How many changes a commit prints.
const SHOWN: usize = 20;

/// The bounds of some DuckLake decimals come from the file, which may be on the
/// host only by now. Data files never change, so an earlier commit has them.
fn keep_decimal_bounds(resources: &mut [Value], known: &Map<String, Value>) {
    let mut earlier: HashMap<&str, Vec<&Value>> = HashMap::new();
    let resources_of = known.get("resources").and_then(Value::as_array);
    for file in resources_of
        .into_iter()
        .flatten()
        .filter_map(|r| r.get("fdl:files")?.as_array())
        .flatten()
    {
        if let Some(path) = file["path"].as_str() {
            earlier.entry(path).or_default().push(file);
        }
    }
    for resource in resources.iter_mut() {
        let decimals: Vec<(String, String)> = resource["schema"]["fields"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|f| {
                let kind = f["fdl:type"].as_str()?;
                kind.starts_with("decimal(")
                    .then(|| Some((f["fdl:id"].as_i64()?.to_string(), kind.to_owned())))?
            })
            .collect();
        if decimals.is_empty() {
            continue;
        }
        let files = resource.get_mut("fdl:files").and_then(Value::as_array_mut);
        // `fdl table add` has just read the file, and gave it its hash.
        for file in files
            .into_iter()
            .flatten()
            .filter(|f| f.get("hash").is_none())
        {
            let same = file["path"].as_str().and_then(|path| earlier.get(path));
            for before in same.into_iter().flatten() {
                if before["bytes"] != file["bytes"] || before["rows"] != file["rows"] {
                    continue;
                }
                for (id, kind) in &decimals {
                    let bound = |side: &str| {
                        let text = before.get(side)?.get(id)?.as_str()?;
                        crate::bounds::normalize(kind, text, side == "upper")
                    };
                    let has = |side: &str| file.get(side).is_some_and(|b| b.get(id).is_some());
                    if has("lower") || has("upper") {
                        continue;
                    }
                    if let (Some(lower), Some(upper)) = (bound("lower"), bound("upper")) {
                        file["lower"][id] = json!(lower);
                        file["upper"][id] = json!(upper);
                    }
                }
            }
        }
    }
}

/// Data files never change, so a file of the previous commit keeps its hash.
/// Returns how many files are neither there nor in the dataset directory.
async fn add_hashes(
    project: &Project,
    resources: &mut [Value],
    previous: Option<&Map<String, Value>>,
    host: Option<&Host>,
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
    let Some(host) = host else {
        return Ok(stored.len());
    };
    let store = &host.store;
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
    if !read.is_empty() {
        host.note_read(project, &read)?;
    }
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
    for key in [DEPENDENCIES, DEFINITIONS] {
        m.insert(
            key.into(),
            json!(crate::upstream::identities(manifest, key)),
        );
    }
    // Profiles follow from the data, a check from where it runs, and compiled SQL
    // may name the time or place of the build.
    if let Some(resources) = m.get_mut("resources").and_then(Value::as_array_mut) {
        for resource in resources.iter_mut().filter_map(Value::as_object_mut) {
            resource.remove(crate::manifest::PROFILE);
            resource.remove(crate::manifest::UNCHECKED);
            resource.remove(crate::manifest::SQL);
            if !crate::manifest::is_document(resource) {
                resource.remove("path");
                // They follow from the files too, and an earlier FDL left some out.
                let files = resource.get_mut("fdl:files").and_then(Value::as_array_mut);
                for file in files.into_iter().flatten().filter_map(Value::as_object_mut) {
                    for key in ["lower", "upper", "nulls"] {
                        file.remove(key);
                    }
                }
            }
            if let Some(schema) = resource.get_mut("schema").and_then(Value::as_object_mut) {
                crate::diff::normalize_keys(schema);
            }
        }
    }
    m
}

pub struct FileInfo {
    pub bytes: u64,
    pub sha256: String,
    pub rows: u64,
    pub lower: Map<String, Value>,
    pub upper: Map<String, Value>,
    pub nulls: Map<String, Value>,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn comparing_keys_does_not_change_their_declared_order() {
        let package = json!({"resources":[{"schema":{
            "uniqueKeys":[["b","a"],["c"]],
            "foreignKeys":[{"fields":["b","a"],"reference":{"fields":["x","y"]}}]
        }}]});
        let first = package.as_object().unwrap();
        let mut second = first.clone();
        second["resources"][0]["schema"] = json!({
            "uniqueKeys":[["c"],["a","b"]],
            "foreignKeys":[{"fields":["a","b"],"reference":{"fields":["y","x"]}}]
        });
        second["resources"][0]["fdl:unchecked"] = json!(["unique_keys", "foreign_keys"]);
        assert_eq!(content(first), content(&second));
        assert_eq!(
            first["resources"][0]["schema"]["uniqueKeys"][0],
            json!(["b", "a"])
        );
        second["resources"][0]["schema"]["foreignKeys"][0]["reference"]["fields"] =
            json!(["x", "y"]);
        assert_ne!(content(first), content(&second));
    }

    #[test]
    fn commit_clock_advances_on_ties_and_rollback() {
        let now = uuid::Uuid::now_v7();
        let first = next_commit(None, now).unwrap();
        let second = next_commit(Some(&first), now).unwrap();
        let third = next_commit(Some(&second), now).unwrap();
        assert!(commit_ms(&first).unwrap() < commit_ms(&second).unwrap());
        assert!(commit_ms(&second).unwrap() < commit_ms(&third).unwrap());
    }
}
