//! `fdl publish`: give a pushed commit a version and list it in the version list.

use crate::package::{self, SOURCE};
use crate::push::{Host, catalog_dir, manifest_name};
use anyhow::{Context, Result, bail};
use semver::Version;
use serde_json::{Map, Value, json};
use std::collections::HashMap;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Level {
    Patch,
    Minor,
    Major,
}

/// Publish commit `id` on `host`. `at_least` raises the level chosen from the
/// schema difference; it cannot lower it.
pub fn publish(host: &Host, id: &str, at_least: Option<Level>) -> Result<Version> {
    let manifest_file = host.dir.join(manifest_name(id));
    let manifest = package::read_object(&manifest_file).with_context(|| {
        format!(
            "commit {id} is not on host {}; run `fdl push` first",
            host.name
        )
    })?;
    let list_file = host.dir.join(SOURCE);
    let mut list = if list_file.exists() {
        package::read_object(&list_file)?
    } else {
        let mut m = Map::new();
        m.insert(
            "name".into(),
            manifest.get("name").cloned().unwrap_or(json!("dataset")),
        );
        m.insert("profile".into(), json!("data-package-catalog"));
        m.insert("resources".into(), json!([]));
        m
    };
    let path = manifest_name(id);
    let entries = list
        .get_mut("resources")
        .and_then(Value::as_array_mut)
        .context("version list has no resources")?;
    if let Some(e) = entries
        .iter()
        .find(|e| e.get("path").and_then(Value::as_str) == Some(path.as_str()))
    {
        bail!(
            "commit {id} is already published as {}",
            e.get("fdl:version").unwrap_or(&Value::Null)
        );
    }

    let latest = entries
        .iter()
        .filter_map(|e| {
            Some((
                Version::parse(e.get("fdl:version")?.as_str()?).ok()?,
                e.clone(),
            ))
        })
        .max_by(|a, b| a.0.cmp(&b.0));
    let version = match &latest {
        None => Version::new(1, 0, 0),
        Some((v, entry)) => {
            let prev_path = entry
                .get("path")
                .and_then(Value::as_str)
                .context("entry without path")?;
            let previous = package::read_object(&host.dir.join(prev_path))?;
            let level = difference(&previous, &manifest)?;
            let level = match at_least {
                Some(l) if l > level => l,
                _ => level,
            };
            bump(v, level)
        }
    };

    for e in entries.iter_mut() {
        if let Some(o) = e.as_object_mut() {
            o.remove("fdl:default");
        }
    }
    entries.push(json!({
        "name": version.to_string(),
        "profile": "data-package",
        "format": "json",
        "path": path,
        "hash": format!("sha256:{}", package::sha256_file(&manifest_file)?),
        "fdl:version": version.to_string(),
        "fdl:commit": id,
        "fdl:catalog": catalog_dir(id),
        "fdl:default": true,
    }));
    package::write_json(&list_file, &Value::Object(list))?;
    Ok(version)
}

fn bump(v: &Version, level: Level) -> Version {
    match level {
        Level::Major => Version::new(v.major + 1, 0, 0),
        Level::Minor => Version::new(v.major, v.minor + 1, 0),
        Level::Patch => Version::new(v.major, v.minor, v.patch + 1),
    }
}

/// Major when a table or column is removed or a column type changes, minor
/// when one is added, patch otherwise.
pub fn difference(previous: &Map<String, Value>, next: &Map<String, Value>) -> Result<Level> {
    let columns = |m: &Map<String, Value>| -> Result<HashMap<String, HashMap<String, String>>> {
        let mut tables = HashMap::new();
        for r in package::resources(m)? {
            let name = r
                .get("name")
                .and_then(Value::as_str)
                .unwrap_or_default()
                .to_string();
            let fields = r
                .get("schema")
                .and_then(|s| s.get("fields"))
                .and_then(Value::as_array)
                .map(|fs| {
                    fs.iter()
                        .filter_map(|f| {
                            Some((
                                f.get("name")?.as_str()?.to_string(),
                                f.get("fdl:type")?.as_str()?.to_string(),
                            ))
                        })
                        .collect()
                })
                .unwrap_or_default();
            tables.insert(name, fields);
        }
        Ok(tables)
    };
    let (before, after) = (columns(previous)?, columns(next)?);
    let mut level = Level::Patch;
    for (table, cols) in &before {
        let Some(new_cols) = after.get(table) else {
            return Ok(Level::Major);
        };
        for (col, kind) in cols {
            match new_cols.get(col) {
                Some(k) if k == kind => {}
                _ => return Ok(Level::Major),
            }
        }
        if new_cols.len() > cols.len() {
            level = Level::Minor;
        }
    }
    if after.len() > before.len() {
        level = Level::Minor;
    }
    Ok(level)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pkg(tables: &[(&str, &[(&str, &str)])]) -> Map<String, Value> {
        let resources: Vec<Value> = tables
            .iter()
            .map(|(t, cols)| {
                let fields: Vec<Value> = cols
                    .iter()
                    .map(|(n, k)| json!({"name": n, "fdl:type": k}))
                    .collect();
                json!({"name": t, "schema": {"fields": fields}})
            })
            .collect();
        json!({"resources": resources}).as_object().unwrap().clone()
    }

    #[test]
    fn levels() {
        let base = pkg(&[("a", &[("x", "int")])]);
        assert_eq!(difference(&base, &base).unwrap(), Level::Patch);
        assert_eq!(
            difference(&base, &pkg(&[("a", &[("x", "int"), ("y", "string")])])).unwrap(),
            Level::Minor
        );
        assert_eq!(
            difference(&base, &pkg(&[("a", &[("x", "int")]), ("b", &[])])).unwrap(),
            Level::Minor
        );
        assert_eq!(
            difference(&base, &pkg(&[("a", &[("x", "long")])])).unwrap(),
            Level::Major
        );
        assert_eq!(
            difference(&base, &pkg(&[("a", &[])])).unwrap(),
            Level::Major
        );
        assert_eq!(
            difference(&base, &pkg(&[("b", &[("x", "int")])])).unwrap(),
            Level::Major
        );
    }
}
