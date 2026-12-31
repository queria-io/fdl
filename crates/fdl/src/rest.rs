//! Static responses for the read-only, single-level Iceberg REST catalog.

use crate::manifest::qualified;
use crate::project::identifier;
use crate::store::Store;
use anyhow::{Context, Result, ensure};
use serde_json::{Map, Value, json};
use std::collections::BTreeMap;

#[derive(Default)]
pub struct Catalog(BTreeMap<String, BTreeMap<String, Value>>);

impl Catalog {
    pub fn add(&mut self, name: &str, location: String, metadata: Value) -> Result<()> {
        let (schema, table) = name.split_once('.').context("missing namespace")?;
        ensure!(
            identifier(schema) && identifier(table),
            "invalid catalog name {name:?}"
        );
        let response = json!({"metadata-location":location,"metadata":metadata,"config":{}});
        let tables = self.0.entry(schema.into()).or_default();
        ensure!(
            tables.insert(table.into(), response).is_none(),
            "duplicate table {name}"
        );
        Ok(())
    }

    // Write leaves before listings. A reader can discover the catalog only
    // once the config object has been installed.
    fn responses(self, listing: fn(String) -> String) -> Vec<(String, Value)> {
        let mut objects = Vec::new();
        let mut listings = Vec::new();
        let mut namespaces = Vec::new();
        for (ns, tables) in self.0 {
            let dir = format!("namespaces/{ns}");
            let mut identifiers = Vec::new();
            for (name, response) in tables {
                objects.push((format!("{dir}/tables/{name}"), response));
                identifiers.push(json!({"namespace":[ns],"name":name}));
            }
            let tables = listing(format!("{dir}/tables"));
            listings.push((tables, json!({"identifiers":identifiers})));
            listings.push((listing(dir), json!({"namespace":[ns],"properties":{}})));
            namespaces.push([ns]);
        }
        objects.extend(listings);
        let all = listing("namespaces".into());
        objects.push((all, json!({"namespaces":namespaces})));
        objects.push(("config".into(), config()));
        objects
    }

    /// The responses for readers of this version, and again for readers of the
    /// latest one: a client puts the prefix after `v1/`.
    fn objects(self, store: &Store, id: &str) -> impl Iterator<Item = (String, Value)> {
        self.responses(listing(store))
            .into_iter()
            .flat_map(move |(path, value)| {
                let latest =
                    (path != "config").then(|| (format!("rest/v1/{id}/{path}"), value.clone()));
                { latest.into_iter() }.chain([(format!("rest/{id}/v1/{path}"), value)])
            })
    }

    pub async fn write(self, store: &Store, id: &str) -> Result<()> {
        for (key, value) in self.objects(store, id) {
            if !store.create(&key, serde_json::to_vec(&value)?).await? {
                let existing = store
                    .read(&key)
                    .await?
                    .with_context(|| format!("missing {key} after conditional write"))?;
                ensure!(
                    serde_json::from_slice::<Value>(&existing.bytes)? == value,
                    "conflicting catalog response at {key}"
                );
            }
        }
        Ok(())
    }
}

/// Where a listing is stored. An object store can hold both `namespaces` and
/// `namespaces/main`. A folder cannot, but static servers answer a request for
/// a folder with its `index.html`.
fn listing(store: &Store) -> fn(String) -> String {
    match store {
        Store::Local(_) => |path| format!("{path}/index.html"),
        Store::S3(_) => |path| path,
    }
}

/// The keys that `Catalog::write` creates for a commit.
pub fn keys(store: &Store, id: &str, resources: &[Map<String, Value>]) -> Result<Vec<String>> {
    let mut catalog = Catalog::default();
    for resource in resources {
        let name = resource["name"].as_str().context("resource without name")?;
        catalog.add(&qualified(name), String::new(), Value::Null)?;
    }
    Ok(catalog.objects(store, id).map(|(key, _)| key).collect())
}

fn config() -> Value {
    json!({
        "defaults":{}, "overrides":{},
        "endpoints":[
            "GET /v1/{prefix}/namespaces",
            "GET /v1/{prefix}/namespaces/{namespace}",
            "GET /v1/{prefix}/namespaces/{namespace}/tables",
            "GET /v1/{prefix}/namespaces/{namespace}/tables/{table}"
        ]
    })
}

/// The latest entry point sends clients to the responses of `id`. DuckDB 1.5
/// follows `prefix` but not `uri`.
fn latest(id: &str) -> Value {
    let mut response = config();
    response["overrides"]["prefix"] = json!(id);
    response
}

/// Point the config at the latest version of the list. False means that a
/// concurrent command changed either: call again.
// Read config before the version list: a concurrent command that changes
// config after this read invalidates our conditional write. Read the list again
// after writing: another version may have been published in between.
pub async fn sync_latest(store: &Store) -> Result<bool> {
    const KEY: &str = "rest/v1/config";
    let current = store.read(KEY).await?;
    let id = latest_commit(store).await?;
    let namespaces = listing(store)(format!("rest/v1/{id}/namespaces"));
    ensure!(
        store.read(&namespaces).await?.is_some(),
        "missing catalog for the latest commit {id}; run fdl push {id} and try again"
    );
    let bytes = serde_json::to_vec(&latest(&id))?;
    let written = match current {
        Some(old) if old.bytes == bytes => return Ok(true),
        Some(old) => store.replace(KEY, bytes, old.etag.as_deref()).await?,
        None => store.create(KEY, bytes).await?,
    };
    Ok(written && latest_commit(store).await? == id)
}

async fn latest_commit(store: &Store) -> Result<String> {
    let list = store
        .read(crate::project::SOURCE)
        .await?
        .context("missing version list")?;
    crate::versions::latest_commit(&serde_json::from_slice(&list.bytes)?)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn single_level_responses_are_written_bottom_up() {
        let mut catalog = Catalog::default();
        let location = "https://example.org/catalog/id/main.t/metadata/v1.metadata.json";
        let metadata = json!({"format-version":3,"current-snapshot-id":42});
        catalog
            .add("main.t", location.into(), metadata.clone())
            .unwrap();
        let objects = catalog.responses(|path| path);
        assert_eq!(objects.len(), 5);
        assert_eq!(
            objects[0],
            (
                "namespaces/main/tables/t".into(),
                json!({"metadata-location":location,"metadata":metadata,"config":{}})
            )
        );
        assert_eq!(
            objects[1],
            (
                "namespaces/main/tables".into(),
                json!({"identifiers":[{"namespace":["main"],"name":"t"}]})
            )
        );
        assert_eq!(
            objects[2],
            (
                "namespaces/main".into(),
                json!({"namespace":["main"],"properties":{}})
            )
        );
        assert_eq!(
            objects[3],
            ("namespaces".into(), json!({"namespaces":[["main"]]}))
        );
        let (key, config) = &objects[4];
        assert_eq!(key, "config");
        assert_eq!(config["defaults"], json!({}));
        assert_eq!(config["overrides"], json!({}));
        let endpoints = config["endpoints"].as_array().unwrap();
        assert_eq!(endpoints.len(), 4);
        assert!(endpoints.iter().all(|v| {
            v.as_str()
                .unwrap()
                .starts_with("GET /v1/{prefix}/namespaces")
        }));
    }
}
