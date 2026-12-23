//! Static responses for the read-only, single-level Iceberg REST catalog.
use crate::{package::identifier, store::Store};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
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
    fn responses(self) -> Vec<(String, Value)> {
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
            listings.push((format!("{dir}/tables"), json!({"identifiers":identifiers})));
            listings.push((dir, json!({"namespace":[ns],"properties":{}})));
            namespaces.push([ns]);
        }
        objects.extend(listings);
        objects.push(("namespaces".into(), json!({"namespaces":namespaces})));
        objects.push(("config".into(), config()));
        objects
    }

    /// The keys that `write` creates.
    pub fn keys(self, id: &str) -> Vec<String> {
        let responses = self.responses().into_iter();
        responses.map(|(path, _)| key(id, &path)).collect()
    }

    pub async fn write(self, store: &Store, id: &str) -> Result<()> {
        for (path, value) in self.responses() {
            let key = key(id, &path);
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

/// The latest entry point sends clients to the pinned catalog of `id`.
fn latest(url: &str, id: &str) -> Value {
    let mut response = config();
    response["overrides"]["uri"] = json!(format!("{url}rest/{id}"));
    response
}

fn key(id: &str, path: &str) -> String {
    format!("rest/{id}/v1/{path}")
}

/// Point the config at the default version of the list. False means that a
/// concurrent command changed either: call again.
// Read config before the version list: a concurrent command that changes
// config after this read invalidates our conditional write. Read the list again
// after writing: the default can go away and come back, and the command that
// brought it back found nothing to change in the config we replaced.
pub async fn sync_default(store: &Store, url: &str) -> Result<bool> {
    if matches!(store, Store::Local(_)) {
        return Ok(true);
    }
    const KEY: &str = "rest/v1/config";
    let current = store.read(KEY).await?;
    let id = default_commit(store).await?;
    ensure!(
        store
            .read(&format!("rest/{id}/v1/namespaces"))
            .await?
            .is_some(),
        "missing catalog for default commit {id}; run fdl push {id} and try again"
    );
    let bytes = serde_json::to_vec(&latest(url, &id))?;
    let written = match current {
        Some(old) if old.bytes == bytes => return Ok(true),
        Some(old) => store.replace(KEY, bytes, old.etag.as_deref()).await?,
        None => store.create(KEY, bytes).await?,
    };
    Ok(written && default_commit(store).await? == id)
}

async fn default_commit(store: &Store) -> Result<String> {
    let list = store
        .read(crate::package::SOURCE)
        .await?
        .context("missing version list")?;
    let list: Value = serde_json::from_slice(&list.bytes)?;
    let id = list["resources"]
        .as_array()
        .context("missing resources")?
        .iter()
        .find(|e| e["fdl:default"] == true)
        .and_then(|e| e["fdl:commit"].as_str())
        .context("missing default commit")?;
    Ok(id.to_owned())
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
        let objects = catalog.responses();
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
