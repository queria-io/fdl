//! What a commit manifest holds: the names of its properties, its tables and
//! documents, and where its files are on a host.

use crate::disk::inside;
use anyhow::{Context, Result, bail};
use serde::Deserialize;
use serde_json::{Map, Value};
use std::collections::{BTreeSet, HashMap};

/// Bundled v2 JSON Schema URLs.
pub const CATALOG_SCHEMA: &str = "https://fdl.queria.io/schemas/v2/catalog.json";
pub const MANIFEST_SCHEMA: &str = "https://fdl.queria.io/schemas/v2/manifest.json";
pub const DATASET_SCHEMA: &str = "https://fdl.queria.io/schemas/v2/dataset.json";
pub const LOCK_SCHEMA: &str = "https://fdl.queria.io/schemas/v2/lock.json";

/// The version that one part of a commit was taken from.
pub const BASE: &str = "fdl:base";
/// The commit whose content was restored.
pub const RESTORED: &str = "fdl:restored";
/// Legacy read-only withdrawal marker in published version lists.
pub const WITHDRAWN: &str = "fdl:withdrawn";
/// When the version was expired, in the entry of the version list.
pub const EXPIRED: &str = "fdl:expired";
/// Set while the files are being deleted, so that no publication relies on them.
pub const EXPIRING: &str = "fdl:expiring";
/// The copy of the DuckLake catalog.
pub const KEPT: &str = "fdl:ducklakeCatalog";
/// The full URL of the data path in the copy, if it has one.
pub const DATA_PATH: &str = "dataPath";

/// The property of a resource that refers to its profile.
pub const PROFILE: &str = "fdl:profile";
/// On a table whose constraints could not be verified at commit time.
pub const UNCHECKED: &str = "fdl:unchecked";
/// In the source, a map from names to `{url, version}`. In a commit manifest,
/// the locked versions at root and the upstream table references on each table.
pub const DEPENDENCIES: &str = "fdl:dependencies";
/// The datasets that define identifiers of columns.
pub const DEFINITIONS: &str = "fdl:definitions";
/// On a table, the other tables of the dataset that it is built from.
pub const DEPENDS_ON: &str = "fdl:dependsOn";
/// On a table, the compiled SQL of its model, if the source asks for it.
pub const SQL: &str = "fdl:sql";
/// On a table or schema, whether it is hidden from listings.
pub const HIDDEN: &str = "fdl:hidden";
/// On a table, the source path of its dbt model in the repository.
pub const SOURCE_PATH: &str = "fdl:sourcePath";
/// On a dataset, the entities it defines.
pub const ENTITIES: &str = "fdl:entities";
/// On a table, the entity relations between its columns.
pub const RELATIONS: &str = "fdl:relations";
/// On a column, the entity identifier name.
pub const ENTITY: &str = "fdl:entity";
/// On a column, true when values are SHA-256 hashes of attached assets.
pub const ASSET_FIELD: &str = "fdl:asset";
/// On a dataset, schema, table, column or entity, non-default translations.
pub const TRANSLATIONS: &str = "fdl:translations";
/// On a schema, table or column, keywords in the default language.
pub const KEYWORDS: &str = "fdl:keywords";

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

/// The commit whose catalog was pushed last, published or not.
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

/// Dataset UUID (`id` in FDL 2.0, with fallback to legacy `fdl:id`).
pub fn dataset_id(obj: &Map<String, Value>) -> Option<&str> {
    obj.get("id")
        .or_else(|| obj.get("fdl:id"))
        .and_then(Value::as_str)
}

/// Primary key array of a table resource (`schema.primaryKey`, with legacy fallback).
pub fn primary_key(resource: &Value) -> Option<&Value> {
    resource
        .pointer("/schema/primaryKey")
        .or_else(|| resource.get("primary_key"))
}

/// Whether a table or schema is hidden in a manifest (`fdl:hidden`, with legacy fallback).
pub fn is_hidden(obj: &Value) -> bool {
    obj.get(HIDDEN) == Some(&Value::Bool(true)) || obj.get("hidden") == Some(&Value::Bool(true))
}

/// Default language tag of a manifest (`languages[0]`, with legacy fallback).
pub fn default_language(manifest: &Map<String, Value>) -> &str {
    manifest
        .get("languages")
        .and_then(Value::as_array)
        .and_then(|langs| langs.first())
        .and_then(Value::as_str)
        .or_else(|| manifest.get("language").and_then(Value::as_str))
        .unwrap_or("und")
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

/// Documents and assets never carry `fdl:files` or `schema`.
/// Tables always carry `schema` (and `fdl:files` in commits), and may also carry `path`.
pub fn is_document(resource: &Map<String, Value>) -> bool {
    !resource.contains_key("fdl:files") && !resource.contains_key("schema")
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
        if !inside(p) {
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

/// Where a commit manifest is written on a host (at the host root so relative
/// Data Package paths resolve directly without parent traversal).
pub fn manifest_name(id: &str) -> String {
    format!("datapackage-{id}.json")
}

/// Legacy commit manifest location from preview hosts.
pub fn legacy_manifest_name(id: &str) -> String {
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

    #[test]
    fn distinguishes_tables_with_path_from_documents() {
        let table_with_path = json!({
            "name": "main.sales",
            "path": ["tables/main/sales/a.parquet"],
            "schema": {"fields": []},
            "fdl:files": []
        });
        let doc = json!({
            "name": "README.md",
            "path": "assets/0000"
        });
        assert!(!is_document(table_with_path.as_object().unwrap()));
        assert!(is_document(doc.as_object().unwrap()));
    }
}
