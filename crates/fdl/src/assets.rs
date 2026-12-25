//! Files that the rows of a table point to, such as photos and map tiles.
//!
//! A column with `asset: true` holds the SHA-256 of a file. The build leaves the
//! files in `data/assets/<SHA-256>.<extension>`, and a commit lists each one as
//! a resource about the tables that name it. They belong to the data.

use crate::add::sql_ident;
use crate::checksum;
use crate::descriptions::qualified;
use crate::documents::{ABOUT, ROLE, mediatype};
use crate::package::{self, Part, Project, sha256_file};
use crate::profile::{Source, Sources, data};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Map, Value, json};
use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::fs;
use std::path::PathBuf;

pub const ASSET: &str = "asset";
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
    // The latest version comes before a commit that is not published.
    earlier: &[&Map<String, Value>],
    part: Option<Part>,
    sources: &mut Sources,
) -> Result<()> {
    let listed = |resource: &Value| resource.as_object().is_some_and(is_asset);
    resources.retain(|r| !listed(r));
    let earlier: Vec<&[Value]> = { earlier.iter() }
        .filter_map(|m| Some(m.get("resources")?.as_array()?.as_slice()))
        .collect();
    if part == Some(Part::Meta) {
        keep_columns(resources, earlier.first().copied().unwrap_or_default());
    }
    let known: BTreeMap<&str, &Value> = { earlier.iter().copied().flatten() }
        .filter(|r| listed(r))
        .filter_map(|r| Some((r["path"].as_str()?, r)))
        .collect();

    let mut used: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    for resource in resources.iter() {
        let columns = columns(resource);
        if columns.is_empty() {
            continue;
        }
        let name = qualified(resource["name"].as_str().unwrap_or_default());
        // The same data names the same files.
        let same = earlier.iter().find(|before| {
            before.iter().any(|p| {
                p["name"] == resource["name"]
                    && data(p) == data(resource)
                    && self::columns(p) == columns
            })
        });
        let about = |asset: &Value| {
            let about = asset[ABOUT].as_array().into_iter().flatten();
            { about }.any(|subject| *subject == name)
        };
        let own: Vec<_> = { same.into_iter().copied().flatten() }
            .filter(|asset| listed(asset) && about(asset))
            .filter_map(|asset| Some(asset["path"].as_str()?.to_owned()))
            .collect();
        // No files may also mean that an older FDL did not list them.
        let unlisted = own.is_empty() && sources.can_read(resource) && part != Some(Part::Meta);
        let paths = if same.is_some() && !unlisted {
            own
        } else {
            let read = { sources.of(resource) }.and_then(|source| read(source, resource, &columns));
            read.with_context(|| {
                format!("cannot read which files the rows of table {name} name; its data files have to be all here, or all in the store of the host that --to names")
            })?
        };
        for path in paths {
            used.entry(path).or_default().insert(name.clone());
        }
    }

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

/// Which columns name files stays as in the data that is kept.
fn keep_columns(resources: &mut [Value], before: &[Value]) {
    for resource in resources {
        let previous = before.iter().find(|p| p["name"] == resource["name"]);
        let fields = resource.pointer_mut("/schema/fields");
        let fields = fields.and_then(Value::as_array_mut);
        for field in fields
            .into_iter()
            .flatten()
            .filter_map(Value::as_object_mut)
        {
            let own = previous.and_then(|p| p["schema"]["fields"].as_array());
            let own = { own.into_iter().flatten() }.find(|f| f["name"] == field["name"]);
            field.shift_remove(ASSET);
            if let Some(asset) = own.and_then(|own| own.get(ASSET)) {
                field.insert(ASSET.into(), asset.clone());
            }
        }
    }
}

fn columns(resource: &Value) -> Vec<&str> {
    let fields = resource["schema"]["fields"].as_array();
    { fields.into_iter().flatten() }
        .filter(|field| field[ASSET] == true)
        .filter_map(|field| field["name"].as_str())
        .collect()
}

fn read(source: &Source, resource: &Value, columns: &[&str]) -> Result<Vec<String>> {
    let mut paths = Vec::new();
    if resource["fdl:files"].as_array().is_none_or(Vec::is_empty) {
        return Ok(paths);
    }
    let relation = source.relation(resource)?;
    for column in columns {
        let ident = sql_ident(column);
        let sql = format!("SELECT DISTINCT {ident} FROM {relation} WHERE {ident} IS NOT NULL");
        let mut query = source.db.prepare(&sql)?;
        for value in query.query_map([], |row| row.get::<_, String>(0))? {
            let value = value?;
            let path = format!("assets/{value}");
            ensure!(
                checksum::named(&path).is_some(),
                "column {column} has a value that is not a SHA-256 in lowercase hexadecimal"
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
