//! The published datasets that this one is built from.

use crate::disk::{from_file_url, read_object, write_json};
use crate::manifest::{DEFINITIONS, DEPENDS_ON, Part, SQL, UPSTREAMS, qualified};
use crate::project::{Project, SOURCE, STATE_DIR};
use crate::store::{RETRIES, Store, check_key, check_location, environment, retrying};
use crate::versions::Listed;
use anyhow::{Context, Result, bail, ensure};
use opendal::{ErrorKind, Operator, services::Http};
use serde_json::{Map, Value, json};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::PathBuf;

const ENTITIES: &str = "entities";

type Object = Map<String, Value>;

/// Names and URLs of the source. The URLs end with a slash.
fn declared(source: &Object, key: &str) -> Result<BTreeMap<String, String>> {
    let entries = source.get(key).and_then(Value::as_object);
    let entries = entries.into_iter().flatten();
    entries
        .map(|(name, url)| {
            let url = url.as_str().unwrap_or_default().trim_end_matches('/');
            let at = format!("{SOURCE}/{key}/{name}");
            ensure!(
                crate::project::identifier(name),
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

async fn get(url: &str, key: &str, with_data: bool) -> Result<Vec<u8>> {
    let found = match find(url, key).await {
        // Queries read an upstream without credentials, so only definitions can
        // come from a dataset that needs them.
        found if with_data || !refused(&found) => found?,
        found => match location(url, environment("AWS_ENDPOINT_URL").ok().as_deref()) {
            Some(location) => {
                let read = async { Store::open(".".as_ref(), &location).await?.read(key).await };
                let object = read
                    .await
                    .with_context(|| format!("cannot read {url}{key} with the S3 credentials"))?;
                object.map(|object| object.bytes)
            }
            None => found?,
        },
    };
    found.with_context(|| format!("{url}{key} not found"))
}

/// Whether credentials could make a difference. Some servers do not tell that a
/// file exists.
fn refused(found: &Result<Option<Vec<u8>>>) -> bool {
    match found {
        Ok(found) => found.is_none(),
        Err(e) => e
            .downcast_ref::<opendal::Error>()
            .is_some_and(|e| e.kind() == ErrorKind::PermissionDenied),
    }
}

/// Where the S3 endpoint has the dataset at `url`. The credentials go to no other
/// server.
fn location(url: &str, endpoint: Option<&str>) -> Option<String> {
    let path = url
        .strip_prefix(endpoint?.trim_end_matches('/'))?
        .strip_prefix('/')?;
    let location = format!("s3://{path}");
    check_location(&location).is_ok().then_some(location)
}

/// A file of a dataset that is served at `url`, or None if it has no such file.
pub async fn find(url: &str, key: &str) -> Result<Option<Vec<u8>>> {
    check_key(key)?;
    if let Some(dir) = from_file_url(url) {
        return match fs::read(dir.join(key)) {
            Ok(data) => Ok(Some(data)),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(e) => Err(e).with_context(|| format!("cannot read {url}{key}")),
        };
    }
    opendal::install_default();
    let site = Operator::new(Http::default().endpoint(url.trim_end_matches('/')))?;
    let site = retrying(site, RETRIES);
    match site.read(key).await {
        Ok(data) => Ok(Some(data.to_vec())),
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e).with_context(|| format!("cannot read {url}{key}")),
    }
}

fn pins(project: &Project) -> PathBuf {
    project.root.join(STATE_DIR).join("upstreams.json")
}

/// `fdl pin`: note the latest version of each upstream and of each dataset that
/// defines identifiers for the next commit.
/// Returns the URL of the Iceberg catalog of each upstream, by name.
pub async fn pin(project: &Project) -> Result<Vec<(String, String)>> {
    let source = project.source()?;
    let upstreams = declared(&source, UPSTREAMS)?;
    let definitions = declared(&source, DEFINITIONS)?;
    if upstreams.is_empty() && definitions.is_empty() {
        bail!(
            "nothing to pin: add datasets under \"{UPSTREAMS}\" or \"{DEFINITIONS}\" in {SOURCE}"
        );
    }
    let mut pinned = Object::new();
    let mut catalogs = Vec::new();
    for (name, url) in upstreams {
        let (entry, _) = latest(&name, &url, true)
            .await
            .with_context(|| format!("upstream {name}"))?;
        let commit = entry["fdl:commit"].as_str().unwrap_or_default();
        catalogs.push((name.clone(), format!("{url}rest/{commit}")));
        pinned.insert(name, entry);
    }
    let mut definers = Object::new();
    for (name, url) in definitions {
        let (mut entry, manifest) = latest(&name, &url, false)
            .await
            .with_context(|| format!("definitions of {name}"))?;
        let entities = manifest.get(ENTITIES).and_then(Value::as_array);
        let names = entities.into_iter().flatten().flat_map(|entity| {
            let former = entity["former_names"].as_array().into_iter().flatten();
            std::iter::once(&entity["name"]).chain(former)
        });
        entry[ENTITIES] = names.cloned().collect();
        definers.insert(name, entry);
    }
    if !definers.is_empty() {
        // No upstream has this name.
        pinned.insert(DEFINITIONS.into(), Value::Object(definers));
    }
    write_json(&pins(project), &Value::Object(pinned))?;
    Ok(catalogs)
}

/// An entry for the latest version, and its manifest.
async fn latest(name: &str, url: &str, with_data: bool) -> Result<(Value, Object)> {
    let list = serde_json::from_slice(&get(url, SOURCE, with_data).await?)
        .context("invalid version list")?;
    let versions = Listed::read(&list).context("it has no versions written by this CLI")?;
    let version = Listed::latest(&versions)?;
    if with_data {
        version.has_data()?;
    }
    // It goes to the environment of the build, and the list is not ours.
    uuid::Uuid::parse_str(&version.commit).context("invalid commit ID")?;
    let manifest = version.verified(&get(url, &version.path, with_data).await?)?;
    let id = manifest.get("fdl:id").context("it has no \"fdl:id\"")?;
    let entry = json!({
        "name": name,
        "url": url,
        "fdl:id": id,
        "fdl:version": version.number.to_string(),
        "fdl:commit": version.commit,
        "hash": version.hash,
    });
    Ok((entry, manifest))
}

/// What `fdl pin` noted.
fn noted(project: &Project) -> Result<Object> {
    let path = pins(project);
    if path.is_file() {
        read_object(&path)
    } else {
        Ok(Object::new())
    }
}

/// The versions with the names that each defines: those of the last `fdl pin`, or
/// else those of `published`. The second list names the datasets without either.
fn definers(
    project: &Project,
    source: &Object,
    published: Option<&Object>,
) -> Result<(Vec<Object>, Vec<String>)> {
    let noted = noted(project)?;
    let earlier = published.and_then(|p| p.get(DEFINITIONS)?.as_array());
    let mut found = Vec::new();
    let mut unknown = Vec::new();
    for (name, url) in declared(source, DEFINITIONS)? {
        let pin = noted.get(DEFINITIONS).and_then(|pins| pins.get(&name));
        let mut entries = pin.into_iter().chain(earlier.into_iter().flatten());
        match entries.find(|e| e["name"] == name && e["url"] == url) {
            Some(entry) => found.extend(entry.as_object().cloned()),
            None => unknown.push(name),
        }
    }
    Ok((found, unknown))
}

fn names(definer: &Object) -> impl Iterator<Item = &str> {
    let names = definer.get(ENTITIES).and_then(Value::as_array);
    names.into_iter().flatten().filter_map(Value::as_str)
}

/// The identifiers that other datasets define, with the names of those datasets.
pub fn defined(
    project: &Project,
    source: &Object,
    published: Option<&Object>,
) -> Result<BTreeMap<String, Vec<String>>> {
    let mut out = BTreeMap::<_, Vec<_>>::new();
    for definer in definers(project, source, published)?.0 {
        let dataset = definer["name"].as_str().unwrap_or_default();
        for name in names(&definer).collect::<BTreeSet<_>>() {
            let datasets = out.entry(name.to_owned()).or_default();
            datasets.push(dataset.to_owned());
        }
    }
    Ok(out)
}

/// Write which versions define the identifiers of the columns in `manifest`. They
/// belong to the metadata: a commit of the data brings none.
fn define(
    project: &Project,
    source: &Object,
    manifest: &mut Object,
    part: Option<Part>,
    published: Option<&Object>,
) -> Result<()> {
    let definers = match part {
        Some(Part::Data) => {
            let entries = published.and_then(|p| p.get(DEFINITIONS)?.as_array());
            let entries = entries.into_iter().flatten();
            entries.filter_map(|e| e.as_object().cloned()).collect()
        }
        Some(Part::Meta) => definers(project, source, published)?.0,
        None => {
            let (found, unknown) = definers(project, source, None)?;
            ensure!(
                unknown.is_empty(),
                "the version of the definitions of {} is unknown: run `fdl pin`",
                unknown.join(", ")
            );
            found
        }
    };
    write_definitions(manifest, definers);
    Ok(())
}

/// Keep of `definers` what the columns of `manifest` use.
pub fn write_definitions(manifest: &mut Object, definers: Vec<Object>) {
    let list = |value: Option<&Value>| value.and_then(Value::as_array).cloned().unwrap_or_default();
    let text = |value: &Value| value.as_str().map(str::to_owned);
    let mut used: BTreeSet<_> = { list(manifest.get("resources")).into_iter() }
        .flat_map(|table| list(table["schema"].get("fields")))
        .filter_map(|field| text(&field["entity"]))
        .collect();
    // The definition of the dataset itself comes first.
    for entity in list(manifest.get(ENTITIES)) {
        used.remove(entity["name"].as_str().unwrap_or_default());
    }
    let entries = definers.into_iter().filter_map(|mut definer| {
        let names: BTreeSet<_> = { names(&definer) }
            .filter(|name| used.contains(*name))
            .map(str::to_owned)
            .collect();
        definer.insert(ENTITIES.into(), json!(names));
        (!names.is_empty()).then_some(definer)
    });
    let entries: Vec<_> = entries.collect();
    manifest.shift_remove(DEFINITIONS);
    if !entries.is_empty() {
        manifest.insert(DEFINITIONS.into(), json!(entries));
    }
}

/// Write the upstreams of the data in `manifest`. The metadata of a commit
/// brings none: the data of `published` keeps its own.
pub fn attach(
    project: &Project,
    manifest: &mut Object,
    part: Option<Part>,
    published: Option<&Object>,
) -> Result<()> {
    let source = project.source()?;
    define(project, &source, manifest, part, published)?;
    if part == Some(Part::Meta) {
        copy(published, manifest);
        return Ok(());
    }
    let declared = declared(&source, UPSTREAMS)?;
    let noted = noted(project)?;
    let mut entries = Vec::new();
    for (name, url) in &declared {
        let entry = noted.get(name).filter(|p| p["url"] == json!(url));
        entries.push(entry.cloned().with_context(|| {
            format!("the version of upstream {name} is unknown: run `fdl pin` before the build")
        })?);
    }
    manifest.shift_remove(UPSTREAMS);
    if !entries.is_empty() {
        manifest.insert(UPSTREAMS.into(), json!(entries));
    }
    let resources = manifest["resources"].as_array_mut();
    let mut tables: Vec<_> = { resources.into_iter().flatten() }
        .filter_map(Value::as_object_mut)
        .filter(|table| !crate::manifest::is_document(table))
        .collect();
    let key = |table: &Object| table["name"].as_str().map(qualified).unwrap_or_default();
    let names = { tables.iter() }
        .map(|table| (key(table).to_lowercase(), key(table)))
        .collect();
    let with_sql = { source.get("fdl:dbt") }.is_some_and(|dbt| dbt["sql"] == true);
    let read = match source.get("fdl:dbt").and_then(|c| c["manifest"].as_str()) {
        Some(path) => read_tables(&read_object(&project.root.join(path))?, &declared, &names),
        None => BTreeMap::new(),
    };
    for table in &mut tables {
        table.shift_remove(UPSTREAMS);
        table.shift_remove(DEPENDS_ON);
        table.shift_remove(SQL);
        if let Some(read) = read.get(&key(table).to_lowercase()) {
            if !read.upstreams.is_empty() {
                table.insert(UPSTREAMS.into(), json!(read.upstreams));
            }
            if !read.own.is_empty() {
                table.insert(DEPENDS_ON.into(), json!(read.own));
            }
            if let Some(sql) = read.sql.as_ref().filter(|_| with_sql) {
                table.insert(SQL.into(), json!(sql));
            }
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

/// The tables that a dbt model reads itself or through other models.
#[derive(Default)]
struct Read {
    /// `<upstream>.<schema>.<table>`, also those behind tables of this dataset.
    upstreams: BTreeSet<String>,
    /// The nearest tables of this dataset.
    own: BTreeSet<String>,
    sql: Option<String>,
}

/// What each dbt model reads. A dbt source belongs to the upstream that its
/// `database` names. `names` has the tables of this dataset by lowercase name.
fn read_tables(
    dbt: &Object,
    declared: &BTreeMap<String, String>,
    names: &BTreeMap<String, String>,
) -> BTreeMap<String, Read> {
    let nothing = json!({});
    let nodes = dbt.get("nodes").unwrap_or(&nothing);
    let sources = dbt.get("sources").unwrap_or(&nothing);
    let name = |node: &Value| {
        let schema = node["schema"].as_str().unwrap_or_default();
        let alias = { node["alias"].as_str() }.filter(|s| !s.is_empty());
        let name = alias.or_else(|| node["name"].as_str()).unwrap_or_default();
        format!("{schema}.{name}").to_lowercase()
    };
    let next = |id: &str| {
        let next = nodes[id]["depends_on"]["nodes"].as_array();
        next.into_iter().flatten().filter_map(Value::as_str)
    };
    let mut out = BTreeMap::new();
    for (id, node) in nodes.as_object().into_iter().flatten() {
        if node["resource_type"] != "model" {
            continue;
        }
        let mut read = Read::default();
        let mut seen = BTreeSet::new();
        let mut pending = vec![id.as_str()];
        while let Some(id) = pending.pop() {
            if !seen.insert(id) {
                continue;
            }
            let source = &sources[id];
            let part = |key: &str| source[key].as_str().unwrap_or_default();
            if declared.contains_key(part("database")) {
                let [schema, table] = [part("schema"), part("identifier")];
                let table = format!("{}.{schema}.{table}", part("database"));
                read.upstreams.insert(table);
            }
            pending.extend(next(id));
        }
        let mut seen = BTreeSet::from([id.as_str()]);
        let mut pending: Vec<_> = next(id).collect();
        while let Some(id) = pending.pop() {
            if !seen.insert(id) {
                continue;
            }
            match names.get(&name(&nodes[id])) {
                Some(table) => {
                    read.own.insert(table.clone());
                }
                None => pending.extend(next(id)),
            }
        }
        // The code of a Python model is no SQL.
        let sql = (node["language"] != "python").then_some(&node["compiled_code"]);
        let sql = sql.and_then(Value::as_str).map(str::trim);
        read.sql = sql.filter(|sql| !sql.is_empty()).map(str::to_owned);
        out.insert(name(node), read);
    }
    out
}

/// What makes an upstream another one. A newer version of the same dataset is
/// no change by itself: it goes out with the data that it changes.
pub fn identities(manifest: &Object, key: &str) -> Vec<Value> {
    let entries = manifest.get(key).and_then(Value::as_array);
    let entries = entries.into_iter().flatten();
    entries
        .map(|e| json!({"name": e["name"], "fdl:id": e["fdl:id"], ENTITIES: e[ENTITIES]}))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn credentials_go_only_to_the_endpoint() {
        let at = |url, endpoint| location(url, Some(endpoint));
        let shop = "https://data.example.com/datasets/acme/shop/";
        let found = Some("s3://datasets/acme/shop/".to_owned());
        assert_eq!(at(shop, "https://data.example.com"), found);
        assert_eq!(at(shop, "https://data.example.com/"), found);
        assert_eq!(at(shop, "https://data.example.co"), None);
        assert_eq!(at(shop, "http://data.example.com"), None);
        assert_eq!(
            at("https://data.example.com/", "https://data.example.com"),
            None
        );
        assert_eq!(location(shop, None), None);
    }

    #[test]
    fn urls_that_must_not_be_public_are_refused() {
        let read = |name: &str, url: &str| {
            declared(
                json!({UPSTREAMS: {name: url}}).as_object().unwrap(),
                UPSTREAMS,
            )
        };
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
    fn models_read_tables_through_other_models() {
        let model = |alias: &str, on: &[&str]| json!({"resource_type": "model", "schema": "main", "alias": alias, "depends_on": {"nodes": on}});
        let source =
            |db: &str, table: &str| json!({"database": db, "schema": "s", "identifier": table});
        let dbt = json!({
            "nodes": {
                "model.stg": model("stg", &["source.a", "source.file", "model.base"]),
                "model.base": model("base", &["seed.x"]),
                "model.mart": model("Mart", &["model.stg", "source.b"]),
                "model.last": model("last", &["model.mart"]),
                "seed.x": {"resource_type": "seed"},
            },
            "sources": {
                "source.a": source("shop", "a"),
                "source.b": source("shop", "b"),
                "source.file": source("other", "c"),
            },
        });
        let declared = BTreeMap::from([("shop".to_owned(), String::new())]);
        // `main.stg` is not published, so what it reads counts for its readers.
        let names = ["main.Mart", "main.base", "main.last"];
        let names = names.map(|n| (n.to_lowercase(), n.to_owned())).into();
        let read = read_tables(dbt.as_object().unwrap(), &declared, &names);
        let show = |part: fn(&Read) -> &BTreeSet<String>| {
            let shown = read.iter().filter(|(_, r)| !part(r).is_empty());
            json!(shown.map(|(k, r)| (k, part(r))).collect::<BTreeMap<_, _>>())
        };
        assert_eq!(
            show(|r| &r.upstreams),
            json!({
                "main.last": ["shop.s.a", "shop.s.b"],
                "main.mart": ["shop.s.a", "shop.s.b"],
                "main.stg": ["shop.s.a"]
            })
        );
        assert_eq!(
            show(|r| &r.own),
            json!({
                "main.last": ["main.Mart"],
                "main.mart": ["main.base"],
                "main.stg": ["main.base"]
            })
        );
    }
}
