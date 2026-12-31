//! `fdl commit`: freeze the source into an immutable manifest.

use crate::disk::sha256_file;
use crate::host::Host;
use crate::manifest::{
    BASE, CIRCUMSTANCES, DATA_PATH, DEFINITIONS, DEPENDENCIES, DataFile, KEPT, MANIFEST_SCHEMA,
    Part, Published, Snapshot, Tables, commit_ms, dataset_id, hashes, now_rfc3339, paths,
};
use crate::project::{Project, SOURCE};
use anyhow::{Context, Result, bail};
use futures::{StreamExt, TryStreamExt};
use serde_json::{Map, Value, json};
use std::collections::HashMap;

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
    manifest: Snapshot,
    /// The manifest that the changes are relative to.
    previous: Option<Snapshot>,
    parent: Option<String>,
    /// The version that one part was taken from.
    base: Option<String>,
    known: Option<Snapshot>,
    /// How many files have no hash.
    unknown: usize,
}

impl Draft {
    fn is_unchanged(&self) -> bool {
        { self.previous.as_ref() }.is_some_and(|p| {
            content(p) == content(&self.manifest)
                && p.tables.len() == self.manifest.tables.len()
                && p.tables
                    .keys()
                    .all(|name| crate::manifest::unchanged(&p.tables, &self.manifest.tables, name))
        })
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
    let resources = draft.manifest.descriptor["resources"]
        .as_array_mut()
        .unwrap();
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
    record(
        project,
        draft.manifest,
        draft.parent,
        authorship,
        crate::local::Inputs::Project(host),
    )
    .await
    .map(Some)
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
    let tables = published
        .filter(|_| part == Some(Part::Meta))
        .map(|p| &p.descriptor);
    let mut checked = crate::descriptions::read(project, tables)?;
    let inputs = std::mem::take(&mut checked.tables);
    if !checked.missing.is_empty() {
        bail!(
            "{}\nimport the data with `fdl table add`, or commit the descriptions alone with --meta-only",
            checked.missing.join("\n")
        );
    }
    let documents = crate::documents::store(project, &checked.documents)?;
    let mut manifest = checked.manifest()?;
    let mut scans = if part == Some(Part::Meta) {
        published.unwrap().tables.clone()
    } else {
        inputs
    };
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
        let name = resource["name"]
            .as_str()
            .context("missing table name")?
            .to_owned();
        if scans.contains_key(&name) {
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
            entries.push(serde_json::from_value(entry)?);
        }
        scans.insert(name, entries);
    }
    // Only author input and documents carry paths.
    for resource in resources.iter_mut().filter_map(Value::as_object_mut) {
        resource.shift_remove("path");
    }
    resources.extend(documents);
    if part == Some(Part::Data)
        && let Some(published) = published
    {
        manifest = crate::parts::with_descriptions(manifest, published)?;
    }
    crate::upstream::attach(
        project,
        &mut manifest,
        part,
        published.map(|p| &p.descriptor),
    )?;
    manifest.insert("$schema".into(), json!(MANIFEST_SCHEMA));
    let base = latest.as_ref().filter(|_| part.is_some());
    let base = base.map(|(id, _)| id.clone());
    let mut parent = project.head()?;
    let mut head = match &parent {
        Some(id) if latest.is_none() || project.commit_dir(id).exists() => {
            if let Some(host) = host {
                Box::pin(crate::local::recover_catalog(project, host, id)).await?;
            }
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
    if let Some(known) = &known {
        keep_decimal_bounds(&manifest, &mut scans, known);
    }
    let unknown = add_hashes(project, &mut scans, known.as_ref(), host).await?;
    // A change of description does not require opening the original delete
    // Parquet again. Reuse only a validated vector for the same two objects.
    if let Some(previous) = &known {
        for (name, files) in &mut scans {
            let Some(old) = previous.tables.get(name) else {
                continue;
            };
            // A table's CRS can stand in for unavailable footers only if every
            // file used to determine it is still present with the same hash.
            let reuse_geometry = old.first().is_some_and(|f| f.geometry.is_some()) && {
                let current: HashMap<_, _> =
                    files.iter().map(|f| (&f.file.path, &f.file)).collect();
                old.iter().all(|f| {
                    f.file.hash.is_some() && current.get(&f.file.path).copied() == Some(&f.file)
                })
            };
            let by_path: HashMap<_, _> = old
                .iter()
                .filter(|f| reuse_geometry || f.vector.is_some())
                .map(|f| (&f.file.path, f))
                .collect();
            for f in files {
                let Some(before) = by_path.get(&f.file.path) else {
                    continue;
                };
                if reuse_geometry {
                    f.geometry = before.geometry.clone();
                }
                if f.file.hash.is_some()
                    && f.deletes.as_ref().is_some_and(|d| d.file.hash.is_some())
                    && f.file == before.file
                    && f.rows == before.rows
                    && f.deletes == before.deletes
                {
                    f.vector = before.vector.clone();
                }
            }
        }
    }
    sources.set_tables(scans.clone());
    let resources = manifest["resources"].as_array_mut().unwrap();
    crate::assets::attach(project, resources, &earlier, part, sources).await?;
    let manifest = Snapshot {
        descriptor: manifest,
        tables: scans,
    };
    Ok(Draft {
        manifest,
        previous,
        parent,
        base,
        known,
        unknown,
    })
}

/// How many changes a commit prints.
const SHOWN: usize = 20;

/// The bounds of some DuckLake decimals come from the file, which may be on the
/// host only by now. Data files never change, so an earlier commit has them.
fn keep_decimal_bounds(manifest: &Map<String, Value>, scans: &mut Tables, known: &Snapshot) {
    for resource in manifest["resources"].as_array().into_iter().flatten() {
        let Some(name) = resource["name"].as_str() else {
            continue;
        };
        let (Some(files), Some(previous)) = (scans.get_mut(name), known.tables.get(name)) else {
            continue;
        };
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
        let by_path: HashMap<_, _> = previous.iter().map(|f| (&f.file.path, f)).collect();
        for file in files.iter_mut().filter(|f| f.file.hash.is_none()) {
            let Some(before) = by_path.get(&file.file.path) else {
                continue;
            };
            if before.file.bytes().ok() != file.file.bytes().ok() || before.rows != file.rows {
                continue;
            }
            for (id, kind) in &decimals {
                let get =
                    |bound: &Option<Value>| bound.as_ref()?.get(id)?.as_str().map(str::to_owned);
                if get(&file.lower).is_some() || get(&file.upper).is_some() {
                    continue;
                }
                if let (Some(lo), Some(hi)) = (
                    get(&before.lower).and_then(|v| crate::bounds::normalize(kind, &v, false)),
                    get(&before.upper).and_then(|v| crate::bounds::normalize(kind, &v, true)),
                ) {
                    file.lower.get_or_insert_with(|| json!({}))[id] = json!(lo);
                    file.upper.get_or_insert_with(|| json!({}))[id] = json!(hi);
                }
            }
        }
    }
}

/// Data files never change, so a file of the previous commit keeps its hash.
/// Returns how many files are neither there nor in the dataset directory.
async fn add_hashes(
    project: &Project,
    resources: &mut Tables,
    previous: Option<&Snapshot>,
    host: Option<&Host>,
) -> Result<usize> {
    let known = previous.map(hashes).transpose()?.unwrap_or_default();
    // Path and size.
    let mut stored = Vec::new();
    let mut add = |data: &mut DataFile| -> Result<()> {
        let file = &mut data.file;
        let path = &file.path;
        if file.hash.is_none() {
            let local = project.root.join(path);
            if let Some(hash) = known.get(path) {
                file.hash = Some(hash.clone());
            } else if local.is_file() {
                file.hash = Some(format!("sha256:{}", sha256_file(&local)?));
            } else {
                stored.push((path.clone(), Some(file.bytes()?)));
            }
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
        if let Some(hash) = read.get(&file.file.path) {
            file.file.hash = Some(hash.clone());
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
    resources: &mut Tables,
    act: &mut dyn FnMut(&mut DataFile) -> Result<()>,
) -> Result<()> {
    for file in resources.values_mut().flatten() {
        act(file)?;
        if let Some(d) = &mut file.deletes {
            act(d)?;
        }
    }
    Ok(())
}

/// The resources of the latest version, then those of the last commit, which
/// may be newer and not published.
fn known(earlier: &[&Snapshot]) -> Option<Snapshot> {
    let mut known = (*earlier.first()?).clone();
    for more in &earlier[1..] {
        for (name, scan) in &more.tables {
            if !known.tables.contains_key(name)
                && let Some(r) = more["resources"]
                    .as_array()?
                    .iter()
                    .find(|r| r["name"] == *name)
            {
                known.tables.insert(name.clone(), scan.clone());
                known["resources"].as_array_mut()?.push(r.clone());
            }
        }
    }
    Some(known)
}

/// Write a commit with the content of `manifest` and make it the latest one.
pub async fn record(
    project: &Project,
    mut manifest: Snapshot,
    parent: Option<String>,
    authorship: Authorship,
    inputs: crate::local::Inputs<'_>,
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
    crate::local::freeze(project, &id, manifest, inputs, None).await?;
    crate::local::advance(project, &id)?;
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
