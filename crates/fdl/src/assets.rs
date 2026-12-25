//! Files that the rows of a table point to, such as photos and map tiles.
//!
//! A column with `asset: true` holds the SHA-256 of a file. The build leaves the
//! files in `data/assets/<SHA-256>.<extension>`, and a commit lists each one as
//! a resource about the tables that name it. They belong to the data.

use crate::add::sql_ident;
use crate::checksum;
use crate::descriptions::qualified;
use crate::documents::{ABOUT, ROLE, mediatype};
use crate::ducklake::Catalog;
use crate::package::{self, Project, sha256_file};
use crate::profile::{Source, data};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Map, Value, json};
use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::fs;
use std::path::PathBuf;

const ASSET: &str = "asset";
const DIR: &str = "data/assets";
/// Missing files that an error shows.
const EXAMPLES: usize = 3;

pub fn is_asset(resource: &Map<String, Value>) -> bool {
    resource.get(ROLE).is_some_and(|role| role == ASSET)
}

/// The files in the dataset directory by their path on a host.
pub fn local(project: &Project) -> Result<HashMap<String, PathBuf>> {
    let dir = project.root.join(DIR);
    let mut out = HashMap::new();
    if !dir.is_dir() {
        return Ok(out);
    }
    for entry in fs::read_dir(dir)? {
        let path = entry?.path();
        let key = path.file_stem().and_then(|stem| stem.to_str());
        let key = key.map(|stem| format!("assets/{stem}"));
        if let Some(key) = key.filter(|key| checksum::named(key).is_some()) {
            out.insert(key, path);
        }
    }
    Ok(out)
}

/// Replace the assets in `resources` with the ones that the tables name. A file
/// that the previous commit lists need not be in the dataset directory.
pub fn attach(
    project: &Project,
    resources: &mut Vec<Value>,
    previous: Option<&Map<String, Value>>,
    ducklake: Option<&Catalog>,
) -> Result<()> {
    let listed = |resource: &Value| resource.as_object().is_some_and(is_asset);
    resources.retain(|r| !listed(r));
    if resources.iter().all(|r| columns(r).is_empty()) {
        return Ok(());
    }
    let before = previous.and_then(|p| p.get("resources"));
    let before = before
        .and_then(Value::as_array)
        .map_or(&[][..], Vec::as_slice);
    let known: BTreeMap<&str, &Value> = { before.iter() }
        .filter(|r| listed(r))
        .filter_map(|r| Some((r["path"].as_str()?, r)))
        .collect();

    let mut source = None;
    let mut used: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    for resource in resources.iter() {
        let columns = columns(resource);
        if columns.is_empty() {
            continue;
        }
        let name = qualified(resource["name"].as_str().unwrap_or_default());
        // The same data names the same files.
        let same = before.iter().any(|p| {
            p["name"] == resource["name"]
                && data(p) == data(resource)
                && self::columns(p) == columns
        });
        let about = |asset: &Value| {
            let about = asset[ABOUT].as_array().into_iter().flatten();
            { about }.any(|subject| *subject == name)
        };
        let mut paths: Vec<_> = { known.iter() }
            .filter(|(_, asset)| same && about(asset))
            .map(|(path, _)| path.to_string())
            .collect();
        if paths.is_empty() {
            let source = source.get_or_insert_with(|| Source::open(project, ducklake));
            let read = match source {
                Ok(source) => read(source, resource, &columns),
                Err(e) => Err(anyhow::anyhow!("{e:#}")),
            };
            paths = read.with_context(|| format!("cannot list the files of table {name}"))?;
        }
        for path in paths {
            used.entry(path).or_default().insert(name.clone());
        }
    }
    // A debug build of DuckDB asserts on dropping a database that loaded DuckLake.
    std::mem::forget(source);

    let local = local(project)?;
    let mut missing = Vec::new();
    for (path, about) in used {
        let mut asset = if let Some(asset) = known.get(path.as_str()) {
            (*asset).clone()
        } else if let Some(file) = local.get(&path) {
            let hash = sha256_file(file)?;
            ensure!(
                checksum::named(&path) == Some(&hash),
                "the SHA-256 of {} is {hash}",
                file.display()
            );
            let mut asset = json!({
                "name": path,
                "path": path,
                "bytes": fs::metadata(file)?.len(),
                "hash": format!("sha256:{hash}"),
            });
            if let Some(mediatype) = mediatype(file) {
                asset["mediatype"] = json!(mediatype);
            }
            asset
        } else {
            missing.push(path);
            continue;
        };
        asset[ABOUT] = json!(about);
        asset[ROLE] = json!(ASSET);
        resources.push(asset);
    }
    if !missing.is_empty() {
        let examples: Vec<_> = { missing.iter() }
            .take(EXAMPLES)
            .filter_map(|path| checksum::named(path))
            .collect();
        bail!(
            "{} files that tables name are neither in {DIR} nor in the previous commit, such as {}",
            missing.len(),
            examples.join(", ")
        );
    }
    Ok(())
}

fn columns(resource: &Value) -> Vec<&str> {
    let fields = resource["schema"]["fields"].as_array();
    { fields.into_iter().flatten() }
        .filter(|field| field[ASSET] == true)
        .filter_map(|field| field["name"].as_str())
        .collect()
}

fn read(source: &Source, resource: &Value, columns: &[&str]) -> Result<Vec<String>> {
    let relation = source.relation(resource)?;
    let mut paths = Vec::new();
    for column in columns {
        let ident = sql_ident(column);
        let sql = format!("SELECT DISTINCT {ident} FROM {relation} WHERE {ident} IS NOT NULL");
        let mut query = source.db.prepare(&sql)?;
        for value in query.query_map([], |row| row.get::<_, String>(0))? {
            let value = value?;
            let path = format!("assets/{value}");
            ensure!(
                checksum::named(&path).is_some(),
                "column {column} has {value:?}, not a SHA-256 in lowercase hexadecimal"
            );
            paths.push(path);
        }
    }
    Ok(paths)
}

/// The assets of a manifest.
pub fn of(manifest: &Map<String, Value>) -> Result<Vec<Map<String, Value>>> {
    let mut assets = package::documents(manifest)?;
    assets.retain(is_asset);
    Ok(assets)
}
