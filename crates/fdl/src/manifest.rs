//! What a commit manifest holds: the names of its properties, its tables and
//! documents, and where its files are on a host.

use anyhow::{Context, Result, bail};
use serde::Deserialize;
use serde_json::{Map, Value};
use std::collections::{BTreeSet, HashMap};

/// Commit manifests follow Data Package 2.0 but list data files only in
/// `fdl:files`, so they name FDL's own profile.
pub const MANIFEST_PROFILE: &str = "https://fdl.queria.io/profiles/2/datapackage.json";

/// The version that one part of a commit was taken from.
pub const BASE: &str = "fdl:base";
/// The commit whose content was restored.
pub const RESTORED: &str = "fdl:restored";
/// The reason, in the entry of the version list and in the record that
/// replaces the manifest.
pub const WITHDRAWN: &str = "fdl:withdrawn";
pub const DELETED: &str = "fdl:deleted";
/// When the data was deleted, in the entry of the version list.
pub const EXPIRED: &str = "fdl:expired";
/// Set while the files are being deleted, so that no publication relies on them.
pub const EXPIRING: &str = "fdl:expiring";
/// The copy of the DuckLake catalog.
pub const KEPT: &str = "fdl:ducklakeCatalog";
/// The full URL of the data path in the copy, if it has one.
pub const DATA_PATH: &str = "dataPath";

/// The property of a resource that refers to its profile.
pub const PROFILE: &str = "fdl:profile";
/// On a table, the kinds of keys that were not checked, so that a later commit
/// checks them.
pub const UNCHECKED: &str = "fdl:unchecked";
/// In the source, a map from names to URLs. In a commit manifest, the versions
/// at its root and the tables that were read in each resource.
pub const UPSTREAMS: &str = "fdl:upstreams";
/// The datasets that define identifiers of columns: a map from names to URLs in
/// the source, and the versions in a commit manifest.
pub const DEFINITIONS: &str = "fdl:definitions";
/// On a table, the other tables of the dataset that it is built from.
pub const DEPENDS_ON: &str = "fdl:dependsOn";
/// On a table, the compiled SQL of its model, if the source asks for it.
pub const SQL: &str = "fdl:sql";

/// `guide` or `image`, and `asset` for a file that a table names.
pub const ROLE: &str = "fdl:role";
/// The schemas and tables that a document is about, and "" for the dataset.
pub const ABOUT: &str = "fdl:about";
/// The names of the documents that a document links to.
pub const LINKS: &str = "fdl:links";
/// The name of the guide that a document translates.
pub const TRANSLATION_OF: &str = "fdl:translationOf";
/// The BCP 47 tag of the language of a translation.
pub const LANGUAGE: &str = "fdl:language";
pub const ASSET: &str = "asset";

/// The commit whose catalog was pushed last, published or not. Stores need not
/// allow writers to list them.
pub const HEAD: &str = "commits/HEAD";

/// What a manifest says about the commit, not about its content.
pub const CIRCUMSTANCES: [&str; 9] = [
    "fdl:commit",
    "fdl:parent",
    "created",
    "fdl:author",
    "fdl:message",
    "fdl:gitHead",
    RESTORED,
    BASE,
    // It follows from the data, as profiles do.
    KEPT,
];

/// The commit ID and manifest of a version.
pub type Published = (String, Map<String, Value>);

pub(crate) fn qualified(name: &str) -> String {
    if name.contains('.') {
        name.into()
    } else {
        format!("main.{name}")
    }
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

pub fn is_asset(resource: &Map<String, Value>) -> bool {
    resource.get(ROLE).is_some_and(|role| role == ASSET)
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

/// A file that a commit refers to: data, deleted rows, a profile, a document or
/// a catalog.
#[derive(Clone, Deserialize)]
pub struct StoredFile {
    pub path: String,
    bytes: Option<u64>,
    pub hash: Option<String>,
    pub mediatype: Option<String>,
}

impl StoredFile {
    fn read(entry: &Value) -> Result<Self> {
        Self::deserialize(entry).context("invalid file entry")
    }

    pub fn bytes(&self) -> Result<u64> {
        { self.bytes }.with_context(|| format!("{} has no size", self.path))
    }

    /// The path, and the size if the manifest says.
    pub fn key(self) -> (String, Option<u64>) {
        (self.path, self.bytes)
    }
}

/// An entry of `fdl:files`, or its deleted rows.
#[derive(Deserialize)]
pub struct DataFile {
    #[serde(flatten)]
    pub file: StoredFile,
    pub rows: Option<u64>,
    /// Null counts by column ID.
    #[serde(default)]
    pub nulls: Map<String, Value>,
    pub lower: Option<Value>,
    pub upper: Option<Value>,
    pub deletes: Option<Box<DataFile>>,
}

impl DataFile {
    pub fn row_count(&self) -> Result<u64> {
        { self.rows }.with_context(|| format!("{} has no row count", self.file.path))
    }
}

/// The data files of a table.
pub fn files(resource: &Map<String, Value>) -> Result<Vec<DataFile>> {
    let files = resource
        .get("fdl:files")
        .context("resource has no fdl:files; was it committed?")?;
    Vec::deserialize(files).context("invalid fdl:files")
}

/// The data files, the files that list their deleted rows and the profile.
pub fn table_files(resource: &Map<String, Value>) -> Result<Vec<StoredFile>> {
    let data = files(resource)?.into_iter().flat_map(|data| {
        let deletes = data.deletes.map(|deletes| deletes.file);
        std::iter::once(data.file).chain(deletes)
    });
    let profile = resource.get(PROFILE).map(StoredFile::read).transpose()?;
    Ok(data.chain(profile).collect())
}

/// The documents and assets of a manifest.
pub fn document_files(manifest: &Map<String, Value>) -> Result<Vec<StoredFile>> {
    let documents = documents(manifest)?.into_iter();
    documents.map(|d| StoredFile::read(&d.into())).collect()
}

/// The copy of the DuckLake catalog, which holds bounds of columns.
pub fn catalog_file(manifest: &Map<String, Value>) -> Result<Option<StoredFile>> {
    manifest.get(KEPT).map(StoredFile::read).transpose()
}

/// All files that a commit refers to. Commits share them.
pub fn all_files(manifest: &Map<String, Value>) -> Result<Vec<StoredFile>> {
    let mut all = document_files(manifest)?;
    for table in tables(manifest)? {
        all.extend(table_files(&table)?);
    }
    all.extend(catalog_file(manifest)?);
    Ok(all)
}

/// The hashes of the files that a commit refers to, by path.
pub fn hashes(manifest: &Map<String, Value>) -> Result<HashMap<String, String>> {
    let files = all_files(manifest)?.into_iter();
    Ok(files.filter_map(|f| Some((f.path, f.hash?))).collect())
}

pub fn all_paths(manifest: &Map<String, Value>) -> Result<BTreeSet<String>> {
    let files = all_files(manifest)?.into_iter();
    Ok(files.map(|file| file.path).collect())
}

/// Where a commit manifest is written on a host. Paths in it are relative to
/// the dataset root.
pub fn manifest_name(id: &str) -> String {
    format!("commits/{id}.json")
}

/// Where a commit's Iceberg metadata is written on a host.
pub fn catalog_dir(id: &str) -> String {
    format!("catalog/{id}/")
}

/// Millisecond time encoded in a commit. This is also the Iceberg snapshot
/// ID and sequence number, independent of the order or destination of pushes.
pub fn commit_ms(id: &str) -> Result<i64> {
    let uuid = uuid::Uuid::parse_str(id)?;
    anyhow::ensure!(uuid.get_version_num() == 7, "expected a UUIDv7 commit ID");
    Ok((uuid.as_u128() >> 80) as i64)
}

pub fn now_rfc3339() -> String {
    chrono::Utc::now().to_rfc3339_opts(chrono::SecondsFormat::Secs, true)
}

/// The part of the source that a commit takes. The other part stays that of the
/// latest version.
#[derive(Clone, Copy, PartialEq)]
pub enum Part {
    Data,
    Meta,
}

/// The assets of a manifest.
pub fn assets(manifest: &Map<String, Value>) -> Result<Vec<Map<String, Value>>> {
    let mut assets = documents(manifest)?;
    assets.retain(is_asset);
    Ok(assets)
}

/// Descriptions of schemas in the manifest. Those of tables and columns are in
/// the resources.
pub const SCHEMAS: &str = "fdl:schemas";

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn rejects_absolute_and_parent_paths() {
        for p in ["/a.parquet", "../a.parquet", "https://x/a.parquet"] {
            let r = json!({"name": "t", "path": [p]});
            assert!(paths(r.as_object().unwrap()).is_err(), "{p}");
        }
    }
}
