//! The published datasets that this one is built from.

use crate::package::{Part, Project, SOURCE, STATE_DIR, read_object, write_json};
use crate::publish::Listed;
use crate::{descriptions::qualified, store::check_key};
use anyhow::{Context, Result, bail, ensure};
use opendal::{ErrorKind, Operator, services::Http};
use serde_json::{Map, Value, json};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::PathBuf;

/// In the source, a map from names to URLs. In a commit manifest, the versions
/// at its root and the tables that were read in each resource.
pub const UPSTREAMS: &str = "fdl:upstreams";

type Object = Map<String, Value>;

/// Names and URLs of the source. The URLs end with a slash.
fn declared(source: &Object) -> Result<BTreeMap<String, String>> {
    let entries = source.get(UPSTREAMS).and_then(Value::as_object);
    let entries = entries.into_iter().flatten();
    entries
        .map(|(name, url)| {
            let url = url.as_str().unwrap_or_default().trim_end_matches('/');
            let at = format!("{SOURCE}/{UPSTREAMS}/{name}");
            ensure!(
                crate::package::identifier(name),
                "{at}: use lowercase letters, digits and '_' in the name"
            );
            let (scheme, rest) = url.split_once("://").unwrap_or_default();
            ensure!(
                matches!(scheme, "https" | "http" | "file") && !rest.is_empty(),
                "{at}: the URL must start with https://, http:// or file://"
            );
            // The URL is copied to the commit manifest, which is public.
            let authority = rest.split('/').next().unwrap_or_default();
            ensure!(
                !rest.contains(|c: char| matches!(c, '?' | '#')
                    || c.is_whitespace()
                    || c.is_control())
                    && !authority.contains('@'),
                "{at}: the URL must not include a user, a query, a fragment or spaces"
            );
            Ok((name.clone(), format!("{url}/")))
        })
        .collect()
}

async fn get(url: &str, key: &str) -> Result<Vec<u8>> {
    check_key(key)?;
    let missing = || format!("{url}{key} not found");
    if let Some(dir) = url.strip_prefix("file://") {
        return fs::read(PathBuf::from(dir).join(key)).with_context(missing);
    }
    opendal::install_default();
    let site = Operator::new(Http::default().endpoint(url.trim_end_matches('/')))?;
    match site.read(key).await {
        Ok(data) => Ok(data.to_vec()),
        Err(e) if e.kind() == ErrorKind::NotFound => bail!(missing()),
        Err(e) => Err(e).with_context(|| format!("cannot read {url}{key}")),
    }
}

fn pins(project: &Project) -> PathBuf {
    project.root.join(STATE_DIR).join("upstreams.json")
}

/// `fdl pin`: note the latest version of each upstream for the next commit.
/// Returns the URL of the Iceberg catalog of each version, by name.
pub async fn pin(project: &Project) -> Result<Vec<(String, String)>> {
    let declared = declared(&project.source()?)?;
    if declared.is_empty() {
        bail!("no upstreams: add them under \"{UPSTREAMS}\" in {SOURCE}");
    }
    let mut pinned = Object::new();
    let mut catalogs = Vec::new();
    for (name, url) in declared {
        let entry = latest(&name, &url)
            .await
            .with_context(|| format!("upstream {name}"))?;
        let commit = entry["fdl:commit"].as_str().unwrap_or_default();
        catalogs.push((name.clone(), format!("{url}rest/{commit}")));
        pinned.insert(name, entry);
    }
    write_json(&pins(project), &Value::Object(pinned))?;
    Ok(catalogs)
}

async fn latest(name: &str, url: &str) -> Result<Value> {
    let list = serde_json::from_slice(&get(url, SOURCE).await?).context("invalid version list")?;
    let versions = Listed::read(&list).context("it has no versions written by this CLI")?;
    let version = Listed::latest(&versions)?;
    version.has_data()?;
    // It goes to the environment of the build, and the list is not ours.
    uuid::Uuid::parse_str(&version.commit).context("invalid commit ID")?;
    let manifest = version.verified(&get(url, &version.path).await?)?;
    let id = manifest.get("fdl:id").context("it has no \"fdl:id\"")?;
    Ok(json!({
        "name": name,
        "url": url,
        "fdl:id": id,
        "fdl:version": version.number.to_string(),
        "fdl:commit": version.commit,
        "hash": version.hash,
    }))
}

/// Write the upstreams of the data in `manifest`. The metadata of a commit
/// brings none: the data of `published` keeps its own.
pub fn attach(
    project: &Project,
    manifest: &mut Object,
    part: Option<Part>,
    published: Option<&Object>,
) -> Result<()> {
    if part == Some(Part::Meta) {
        copy(published, manifest);
        return Ok(());
    }
    let source = project.source()?;
    let declared = declared(&source)?;
    let path = pins(project);
    let pinned = if path.is_file() {
        read_object(&path)?
    } else {
        Object::new()
    };
    let mut entries = Vec::new();
    for (name, url) in &declared {
        let entry = pinned.get(name).filter(|p| p["url"] == json!(url));
        entries.push(entry.cloned().with_context(|| {
            format!("the version of upstream {name} is unknown: run `fdl pin` before the build")
        })?);
    }
    manifest.shift_remove(UPSTREAMS);
    if !entries.is_empty() {
        manifest.insert(UPSTREAMS.into(), json!(entries));
    }
    let read = match source.get("fdl:dbt").and_then(|c| c["manifest"].as_str()) {
        Some(path) if !declared.is_empty() => {
            read_tables(&read_object(&project.root.join(path))?, &declared)
        }
        _ => BTreeMap::new(),
    };
    let resources = manifest["resources"].as_array_mut();
    for table in resources.into_iter().flatten() {
        let Some(table) = table.as_object_mut() else {
            continue;
        };
        table.shift_remove(UPSTREAMS);
        let name = table["name"].as_str().map(qualified).unwrap_or_default();
        if let Some(tables) = read.get(&name.to_lowercase())
            && !crate::package::is_document(table)
        {
            table.insert(UPSTREAMS.into(), json!(tables));
        }
    }
    Ok(())
}

/// Give `to` the upstreams of `from`, whose data it has.
pub fn copy(from: Option<&Object>, to: &mut Object) {
    to.shift_remove(UPSTREAMS);
    let entries = from.and_then(|from| from.get(UPSTREAMS)).cloned();
    to.extend(entries.map(|entries| (UPSTREAMS.to_owned(), entries)));
}

/// For each dbt model, the tables of upstreams that it reads itself or through
/// other models, as `<upstream>.<schema>.<table>`. A dbt source belongs to the
/// upstream that its `database` names.
fn read_tables(
    dbt: &Object,
    declared: &BTreeMap<String, String>,
) -> BTreeMap<String, BTreeSet<String>> {
    let nothing = json!({});
    let nodes = dbt.get("nodes").unwrap_or(&nothing);
    let sources = dbt.get("sources").unwrap_or(&nothing);
    let mut out = BTreeMap::new();
    for (id, node) in nodes.as_object().into_iter().flatten() {
        if node["resource_type"] != "model" {
            continue;
        }
        let mut seen = BTreeSet::new();
        let mut pending = vec![id.as_str()];
        let mut tables = BTreeSet::new();
        while let Some(id) = pending.pop() {
            if !seen.insert(id) {
                continue;
            }
            let source = &sources[id];
            let part = |key: &str| source[key].as_str().unwrap_or_default();
            if declared.contains_key(part("database")) {
                let [schema, table] = [part("schema"), part("identifier")];
                tables.insert(format!("{}.{schema}.{table}", part("database")));
            }
            let next = nodes[id]["depends_on"]["nodes"].as_array();
            pending.extend(next.into_iter().flatten().filter_map(Value::as_str));
        }
        if !tables.is_empty() {
            let schema = node["schema"].as_str().unwrap_or_default();
            let alias = { node["alias"].as_str() }.filter(|s| !s.is_empty());
            let name = alias.or_else(|| node["name"].as_str()).unwrap_or_default();
            out.insert(format!("{schema}.{name}").to_lowercase(), tables);
        }
    }
    out
}

/// What makes an upstream another one. A newer version of the same dataset is
/// no change by itself: it goes out with the data that it changes.
pub fn identities(manifest: &Object) -> Vec<Value> {
    let entries = manifest.get(UPSTREAMS).and_then(Value::as_array);
    let entries = entries.into_iter().flatten();
    entries
        .map(|e| json!({"name": e["name"], "fdl:id": e["fdl:id"]}))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn urls_that_must_not_be_public_are_refused() {
        let read =
            |name: &str, url: &str| declared(json!({UPSTREAMS: {name: url}}).as_object().unwrap());
        let ok = read("shop", "https://example.com/shop").unwrap();
        assert_eq!(ok["shop"], "https://example.com/shop/");
        for (name, url) in [
            ("shop", "https://me:secret@example.com/shop"),
            ("shop", "https://example.com/shop?key=1"),
            ("shop", "s3://bucket/shop"),
            ("shop", "https://example.com/shop\nPATH=/tmp"),
            ("shop", "../shop"),
            ("a.b", "https://example.com/shop"),
        ] {
            assert!(read(name, url).is_err(), "{name} {url}");
        }
    }

    #[test]
    fn models_read_upstreams_through_other_models() {
        let model = |alias: &str, on: &[&str]| json!({"resource_type": "model", "schema": "main", "alias": alias, "depends_on": {"nodes": on}});
        let source =
            |db: &str, table: &str| json!({"database": db, "schema": "s", "identifier": table});
        let dbt = json!({
            "nodes": {
                "model.stg": model("stg", &["source.a", "source.file"]),
                "model.mart": model("Mart", &["model.stg", "source.b"]),
                "model.own": model("own", &["seed.x"]),
                "seed.x": {"resource_type": "seed"},
            },
            "sources": {
                "source.a": source("shop", "a"),
                "source.b": source("shop", "b"),
                "source.file": source("other", "c"),
            },
        });
        let declared = BTreeMap::from([("shop".to_owned(), String::new())]);
        assert_eq!(
            json!(read_tables(dbt.as_object().unwrap(), &declared)),
            json!({"main.mart": ["shop.s.a", "shop.s.b"], "main.stg": ["shop.s.a"]})
        );
    }
}
