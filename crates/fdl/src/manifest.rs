//! What a commit manifest holds: the names of its properties, its tables and
//! documents, and where its files are on a host.

use crate::disk::inside;
use anyhow::{Context, Result, bail};
use serde::{Deserialize, Serialize};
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

/// On a column, `entity`, `time`, `category` or `measure`. On a document, `guide` or
/// `image`, and `asset` for a file that a table names.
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
pub type Published = (String, Snapshot);

/// Only the descriptor is serialized. Scans are derived from Iceberg or the builder.
pub type Tables = HashMap<String, Vec<DataFile>>;

#[derive(Clone, Debug)]
pub struct Snapshot {
    pub descriptor: Map<String, Value>,
    pub tables: Tables,
}

impl std::ops::Deref for Snapshot {
    type Target = Map<String, Value>;
    fn deref(&self) -> &Self::Target {
        &self.descriptor
    }
}
impl std::ops::DerefMut for Snapshot {
    fn deref_mut(&mut self) -> &mut Self::Target {
        &mut self.descriptor
    }
}

pub fn scan<'a>(tables: &'a Tables, name: &str) -> Result<&'a [DataFile]> {
    tables
        .get(name)
        .map(Vec::as_slice)
        .with_context(|| format!("missing Iceberg scan for {name}"))
}

pub fn unchanged(a: &Tables, b: &Tables, name: &str) -> bool {
    let (Some(a), Some(b)) = (a.get(name), b.get(name)) else {
        return false;
    };
    a.len() == b.len()
        && a.iter()
            .zip(b)
            .all(|(a, b)| a.file == b.file && a.rows == b.rows && a.deletes == b.deletes)
}

pub(crate) fn qualified(name: &str) -> String {
    if name.contains('.') {
        name.into()
    } else {
        format!("main.{name}")
    }
}

/// Dataset UUID (`id` in FDL 2.0).
pub fn dataset_id(obj: &Map<String, Value>) -> Option<&str> {
    obj.get("id").and_then(Value::as_str)
}

/// Primary key array of a table resource (`schema.primaryKey`).
pub fn primary_key(resource: &Value) -> Option<&Value> {
    resource.pointer("/schema/primaryKey")
}

/// Whether a table or schema is hidden in a manifest (`fdl:hidden`).
pub fn is_hidden(obj: &Value) -> bool {
    obj.get(HIDDEN) == Some(&Value::Bool(true))
}

/// Default language tag of a manifest (`languages[0]`, or `"und"`).
pub fn default_language(manifest: &Map<String, Value>) -> &str {
    manifest
        .get("languages")
        .and_then(Value::as_array)
        .and_then(|langs| langs.first())
        .and_then(Value::as_str)
        .unwrap_or("und")
}

/// Parse a commit manifest from JSON bytes and normalize any legacy (pre-2.0)
/// manifest into the canonical FDL descriptor.
/// Callers must verify any published SHA-256 hash against the raw `bytes` first.
pub fn parse_manifest(bytes: &[u8]) -> Result<Map<String, Value>> {
    let obj: Map<String, Value> = serde_json::from_slice(bytes)?;
    Ok(normalize_manifest(obj))
}

/// Give a column written before `fdl:role` the role that its other properties imply.
fn assign_role(field: &mut Map<String, Value>) {
    let dimension = field.shift_remove("fdl:dimension");
    if field.contains_key(ROLE) {
        return;
    }
    let role = match dimension.as_ref().and_then(Value::as_str) {
        _ if field.contains_key(ENTITY) => "entity",
        Some("categorical") => "category",
        Some("time") => "time",
        _ if field.contains_key("fdl:granularity") => "time",
        _ => return,
    };
    field.insert(ROLE.into(), role.into());
}

/// Normalize a parsed commit manifest object into canonical FDL 2.0 form.
/// Already-v2 manifests (`$schema == MANIFEST_SCHEMA`) only get the roles of their
/// columns, and legacy withdrawal tombstones (`fdl:withdrawn` without `resources`)
/// are returned unchanged.
pub fn normalize_manifest(mut obj: Map<String, Value>) -> Map<String, Value> {
    if obj.contains_key(WITHDRAWN) && !obj.contains_key("resources") {
        return obj;
    }
    if obj.get("$schema").and_then(Value::as_str) == Some(MANIFEST_SCHEMA) {
        // Release candidates wrote `fdl:dimension` under the same `$schema`.
        let resources = obj.get_mut("resources").and_then(Value::as_array_mut);
        for resource in resources.into_iter().flatten() {
            let fields = resource.pointer_mut("/schema/fields");
            let fields = fields.and_then(Value::as_array_mut).into_iter().flatten();
            fields
                .filter_map(Value::as_object_mut)
                .for_each(assign_role);
        }
        return obj;
    }
    obj.insert("$schema".into(), Value::String(MANIFEST_SCHEMA.into()));
    if !obj.contains_key("id")
        && let Some(id) = obj.shift_remove("fdl:id")
    {
        obj.insert("id".into(), id);
    } else {
        obj.shift_remove("fdl:id");
    }

    // Tables that do not say so are told by what only tables have.
    let resources = obj.get_mut("resources").and_then(Value::as_array_mut);
    for resource in resources.into_iter().flatten() {
        if let Some(resource) = resource.as_object_mut()
            && (resource.contains_key("fdl:files") || resource.contains_key("schema"))
        {
            resource.insert("type".into(), "table".into());
        }
    }

    // Determine default language and `languages` array matching `Checked::manifest()`.
    let explicit_lang = obj
        .shift_remove("language")
        .and_then(|v| v.as_str().map(str::to_owned));
    let default_lang = if let Some(langs) = obj.get("languages").and_then(Value::as_array) {
        langs
            .first()
            .and_then(Value::as_str)
            .unwrap_or("und")
            .to_owned()
    } else {
        let mut all_tags = BTreeSet::new();
        let mut has_und = false;
        let mut doc_langs = Vec::new();
        let mut scan_obj = |val: &Value| {
            for key in [
                "title",
                "description",
                "topics",
                "keywords",
                KEYWORDS,
                "synonyms",
                "fdl:synonyms",
            ] {
                if let Some(map) = val.get(key).and_then(Value::as_object) {
                    for tag in map.keys() {
                        if tag == "und" {
                            has_und = true;
                        } else {
                            all_tags.insert(tag.clone());
                        }
                    }
                }
            }
        };
        let root_val = Value::Object(obj.clone());
        scan_obj(&root_val);
        for key in ["entities", ENTITIES] {
            for e in root_val
                .get(key)
                .and_then(Value::as_array)
                .into_iter()
                .flatten()
            {
                scan_obj(e);
            }
        }
        for s in root_val
            .get(SCHEMAS)
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
        {
            scan_obj(s);
        }
        for r in root_val
            .get("resources")
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
        {
            if let Some(ro) = r.as_object()
                && is_document(ro)
            {
                if let Some(lang) = ro.get(LANGUAGE).and_then(Value::as_str) {
                    doc_langs.push(lang.to_owned());
                }
                continue;
            }
            scan_obj(r);
            for f in r
                .pointer("/schema/fields")
                .and_then(Value::as_array)
                .into_iter()
                .flatten()
            {
                scan_obj(f);
            }
        }
        drop(scan_obj);
        all_tags.extend(doc_langs);
        let (default_lang, languages) = match explicit_lang {
            Some(lang) => {
                let mut langs = vec![lang.clone()];
                for tag in &all_tags {
                    if tag != &lang {
                        langs.push(tag.clone());
                    }
                }
                (lang, Some(langs))
            }
            None if all_tags.is_empty() => ("und".to_owned(), None),
            None if has_und => {
                let mut langs = vec!["und".to_owned()];
                langs.extend(all_tags);
                ("und".to_owned(), Some(langs))
            }
            None => {
                let langs: Vec<_> = all_tags.into_iter().collect();
                (langs[0].clone(), Some(langs))
            }
        };
        if let Some(langs) = languages {
            obj.insert("languages".into(), serde_json::json!(langs));
        }
        default_lang
    };

    // Root metadata normalization.
    if !obj.contains_key("keywords") {
        rename_key(&mut obj, "topics", "keywords");
    } else {
        obj.shift_remove("topics");
    }
    split_multilingual_legacy(&mut obj, &default_lang, "keywords");
    rename_key(&mut obj, "repository", "fdl:repository");
    rename_key(&mut obj, "update_frequency", "fdl:updateFrequency");
    rename_key(&mut obj, "temporal_coverage", "fdl:temporalCoverage");
    rename_key(&mut obj, "spatial_coverage", "fdl:spatialCoverage");
    rename_key(&mut obj, "annotations", "fdl:annotations");
    if let Some(v) = obj.shift_remove("licenses") {
        obj.insert("licenses".into(), normalize_legacy_licenses(v));
    }
    if let Some(v) = obj.shift_remove("sources") {
        obj.insert("sources".into(), normalize_legacy_sources(v));
    }
    if let Some(v) = obj.shift_remove("contributors") {
        obj.insert("contributors".into(), normalize_legacy_contributors(v));
    }
    if !obj.contains_key(ENTITIES) {
        rename_key(&mut obj, "entities", ENTITIES);
    } else {
        obj.shift_remove("entities");
    }
    if let Some(entities) = obj.get_mut(ENTITIES).and_then(Value::as_array_mut) {
        for entity in entities.iter_mut().filter_map(Value::as_object_mut) {
            if !entity.contains_key("keywords") && !entity.contains_key(KEYWORDS) {
                rename_key(entity, "topics", "keywords");
            }
            split_multilingual_legacy(entity, &default_lang, KEYWORDS);
            rename_key(entity, "former_names", "fdl:formerNames");
            if let Some(reg) = entity.get_mut("register").and_then(Value::as_object_mut)
                && let Some(t) = reg.get("table").and_then(Value::as_str).map(qualified)
            {
                reg.insert("table".into(), Value::String(t));
            }
        }
    }
    if !obj.contains_key(DEPENDENCIES) {
        rename_key(&mut obj, "fdl:upstreams", DEPENDENCIES);
    } else {
        obj.shift_remove("fdl:upstreams");
    }
    for key in [DEPENDENCIES, DEFINITIONS] {
        if let Some(list) = obj.get_mut(key).and_then(Value::as_array_mut) {
            for item in list.iter_mut().filter_map(Value::as_object_mut) {
                if !item.contains_key("id") {
                    rename_key(item, "fdl:id", "id");
                } else {
                    item.shift_remove("fdl:id");
                }
                if !item.contains_key("version") {
                    rename_key(item, "fdl:version", "version");
                } else {
                    item.shift_remove("fdl:version");
                }
                if !item.contains_key("commit") {
                    rename_key(item, "fdl:commit", "commit");
                } else {
                    item.shift_remove("fdl:commit");
                }
            }
        }
    }

    // Schema descriptions normalization.
    if let Some(schemas) = obj.get_mut(SCHEMAS).and_then(Value::as_array_mut) {
        for schema in schemas.iter_mut().filter_map(Value::as_object_mut) {
            if !schema.contains_key("keywords") && !schema.contains_key(KEYWORDS) {
                rename_key(schema, "topics", "keywords");
            }
            split_multilingual_legacy(schema, &default_lang, KEYWORDS);
            rename_key(schema, "hidden", HIDDEN);
            rename_key(schema, "annotations", "fdl:annotations");
        }
    }

    // Resources normalization.
    if let Some(resources) = obj.get_mut("resources").and_then(Value::as_array_mut) {
        for resource in resources.iter_mut().filter_map(Value::as_object_mut) {
            if is_document(resource) {
                continue;
            }
            if let Some(name) = resource.get("name").and_then(Value::as_str).map(qualified) {
                resource.insert("name".into(), Value::String(name));
            }
            resource.insert("format".into(), Value::String("parquet".into()));
            resource.insert(
                "mediatype".into(),
                Value::String("application/vnd.apache.parquet".into()),
            );
            if !resource.contains_key("keywords") && !resource.contains_key(KEYWORDS) {
                rename_key(resource, "topics", "keywords");
            }
            split_multilingual_legacy(resource, &default_lang, KEYWORDS);
            if let Some(v) = resource.shift_remove("licenses") {
                resource.insert("licenses".into(), normalize_legacy_licenses(v));
            }
            if let Some(v) = resource.shift_remove("sources") {
                resource.insert("sources".into(), normalize_legacy_sources(v));
            }
            rename_key(resource, "temporal_coverage", "fdl:temporalCoverage");
            rename_key(resource, "spatial_coverage", "fdl:spatialCoverage");
            rename_key(resource, "relations", RELATIONS);
            rename_key(resource, "metrics", "fdl:metrics");
            if let Some(metrics) = resource
                .get_mut("fdl:metrics")
                .and_then(Value::as_array_mut)
            {
                for m in metrics.iter_mut().filter_map(Value::as_object_mut) {
                    if let Some(desc) = m.get("description").and_then(Value::as_object) {
                        let text = desc
                            .get(&default_lang)
                            .or_else(|| desc.values().next())
                            .and_then(Value::as_str)
                            .map(str::to_owned);
                        match text {
                            Some(s) if !s.is_empty() => {
                                m.insert("description".into(), Value::String(s));
                            }
                            _ => {
                                m.shift_remove("description");
                            }
                        }
                    }
                }
            }
            rename_key(resource, "annotations", "fdl:annotations");
            rename_key(resource, "source_path", SOURCE_PATH);
            let is_hid = resource.shift_remove("hidden") == Some(Value::Bool(true))
                || resource.get(HIDDEN) == Some(&Value::Bool(true));
            resource.shift_remove(HIDDEN);
            if is_hid {
                resource.insert(HIDDEN.into(), Value::Bool(true));
            }
            if !resource.contains_key(DEPENDENCIES) {
                rename_key(resource, "fdl:upstreams", DEPENDENCIES);
            } else {
                resource.shift_remove("fdl:upstreams");
            }
            if let Some(deps) = resource.get_mut(DEPENDS_ON).and_then(Value::as_array_mut) {
                for d in deps.iter_mut() {
                    if let Some(s) = d.as_str() {
                        *d = Value::String(qualified(s));
                    }
                }
            }
            let legacy_pk = resource.shift_remove("primary_key");
            let mut field_types: HashMap<String, String> = HashMap::new();
            if let Some(schema) = resource.get_mut("schema").and_then(Value::as_object_mut) {
                if let Some(pk) = legacy_pk
                    && !schema.contains_key("primaryKey")
                {
                    schema.insert("primaryKey".into(), pk);
                }
                if let Some(fks) = schema.get_mut("foreignKeys").and_then(Value::as_array_mut) {
                    for fk in fks.iter_mut().filter_map(Value::as_object_mut) {
                        if let Some(rf) = fk.get_mut("reference").and_then(Value::as_object_mut)
                            && let Some(res) =
                                rf.get("resource").and_then(Value::as_str).map(qualified)
                        {
                            rf.insert("resource".into(), Value::String(res));
                        }
                    }
                }
                if let Some(fields) = schema.get_mut("fields").and_then(Value::as_array_mut) {
                    for f in fields.iter_mut().filter_map(Value::as_object_mut) {
                        if !f.contains_key("keywords") && !f.contains_key(KEYWORDS) {
                            rename_key(f, "topics", "keywords");
                        }
                        split_multilingual_legacy(f, &default_lang, KEYWORDS);
                        rename_key(f, "entity", ENTITY);
                        rename_key(f, "dimension", "fdl:dimension");
                        rename_key(f, "granularity", "fdl:granularity");
                        assign_role(f);
                        rename_key(f, "asset", ASSET_FIELD);
                        rename_key(f, "annotations", "fdl:annotations");
                        if let (Some(fid), Some(ftype)) = (
                            f.get("fdl:id").and_then(Value::as_i64),
                            f.get("fdl:type").and_then(Value::as_str),
                        ) {
                            field_types.insert(fid.to_string(), ftype.to_owned());
                        }
                    }
                }
            }
            if let Some(files) = resource.get_mut("fdl:files").and_then(Value::as_array_mut) {
                for file in files.iter_mut().filter_map(Value::as_object_mut) {
                    for (bound_key, is_upper) in [("lower", false), ("upper", true)] {
                        if let Some(bounds) = file.get_mut(bound_key).and_then(Value::as_object_mut)
                        {
                            let mut normalized = Map::new();
                            for (col_id, val) in bounds.iter() {
                                let Some(raw) = val.as_str() else {
                                    continue;
                                };
                                if let Some(ftype) = field_types.get(col_id) {
                                    if let Some(canon) =
                                        crate::bounds::normalize(ftype, raw, is_upper)
                                    {
                                        normalized.insert(col_id.clone(), Value::String(canon));
                                    }
                                } else {
                                    normalized.insert(col_id.clone(), Value::String(raw.into()));
                                }
                            }
                            if normalized.is_empty() {
                                file.shift_remove(bound_key);
                            } else {
                                file.insert(bound_key.into(), Value::Object(normalized));
                            }
                        }
                    }
                }
            }
        }
    }

    obj
}

fn rename_key(obj: &mut Map<String, Value>, from: &str, to: &str) {
    if let Some(v) = obj.shift_remove(from)
        && !obj.contains_key(to)
    {
        obj.insert(to.into(), v);
    }
}

fn split_multilingual_legacy(obj: &mut Map<String, Value>, default_lang: &str, keywords_key: &str) {
    let mut translations: std::collections::BTreeMap<String, Map<String, Value>> =
        std::collections::BTreeMap::new();
    if let Some(existing) = obj.shift_remove(TRANSLATIONS)
        && let Some(map) = existing.as_object()
    {
        for (lang, fields) in map {
            if let Some(f) = fields.as_object() {
                translations.insert(lang.clone(), f.clone());
            }
        }
    }
    for (src, dst, trans_key) in [
        ("title", "title", "title"),
        ("description", "description", "description"),
        ("keywords", keywords_key, "keywords"),
        ("synonyms", "fdl:synonyms", "synonyms"),
    ] {
        let Some(value) = obj.shift_remove(src) else {
            continue;
        };
        if let Some(map) = value.as_object() {
            for (lang, text) in map {
                if lang == default_lang {
                    obj.insert(dst.into(), text.clone());
                } else {
                    translations
                        .entry(lang.clone())
                        .or_default()
                        .insert(trans_key.into(), text.clone());
                }
            }
        } else {
            obj.insert(dst.into(), value);
        }
    }
    if !translations.is_empty() {
        let map: Map<String, Value> = translations
            .into_iter()
            .map(|(lang, fields)| (lang, Value::Object(fields)))
            .collect();
        obj.insert(TRANSLATIONS.into(), Value::Object(map));
    }
}

fn normalize_legacy_licenses(value: Value) -> Value {
    let Some(list) = value.as_array() else {
        return value;
    };
    Value::Array(
        list.iter()
            .map(|entry| {
                if let Some(s) = entry.as_str() {
                    let mut out = Map::new();
                    out.insert("name".into(), Value::String(s.to_owned()));
                    return Value::Object(out);
                }
                let Some(obj) = entry.as_object() else {
                    return entry.clone();
                };
                let mut out = obj.clone();
                rename_key(&mut out, "id", "name");
                rename_key(&mut out, "url", "path");
                rename_key(&mut out, "commercial_use", "fdl:commercialUse");
                rename_key(&mut out, "share_alike", "fdl:shareAlike");
                rename_key(&mut out, "attribution_required", "fdl:attributionRequired");
                Value::Object(out)
            })
            .collect(),
    )
}

fn normalize_legacy_sources(value: Value) -> Value {
    let Some(list) = value.as_array() else {
        return value;
    };
    Value::Array(
        list.iter()
            .map(|entry| {
                let Some(obj) = entry.as_object() else {
                    return entry.clone();
                };
                let mut out = obj.clone();
                rename_key(&mut out, "id", "fdl:id");
                rename_key(&mut out, "url", "path");
                Value::Object(out)
            })
            .collect(),
    )
}

fn normalize_legacy_contributors(value: Value) -> Value {
    let Some(list) = value.as_array() else {
        return value;
    };
    Value::Array(
        list.iter()
            .map(|entry| {
                let Some(obj) = entry.as_object() else {
                    return entry.clone();
                };
                let mut out = obj.clone();
                rename_key(&mut out, "id", "fdl:id");
                rename_key(&mut out, "url", "path");
                Value::Object(out)
            })
            .collect(),
    )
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

/// Every table has `type: "table"`. The other resources are documents and assets.
pub fn is_document(resource: &Map<String, Value>) -> bool {
    resource.get("type").is_none_or(|kind| kind != "table")
}

pub fn is_table(resource: &Value) -> bool {
    resource["type"] == "table"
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
#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
pub struct StoredFile {
    pub path: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub bytes: Option<u64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub hash: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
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

/// One file in an Iceberg scan or its DuckLake deletion source.
#[derive(Clone, Debug, PartialEq, Deserialize, Serialize)]
pub struct DataFile {
    #[serde(flatten)]
    pub file: StoredFile,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub rows: Option<u64>,
    /// Null counts by column ID.
    #[serde(default, skip_serializing_if = "Map::is_empty")]
    pub nulls: Map<String, Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub lower: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub upper: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub deletes: Option<Box<DataFile>>,
    /// Geometry types from a validated snapshot. They apply to the complete
    /// file set, not necessarily to a single Parquet file after schema changes.
    #[serde(skip)]
    pub geometry: Option<std::sync::Arc<std::collections::BTreeMap<i64, String>>>,
    /// Validated Puffin blob, independent of the host URI in the footer.
    #[serde(skip)]
    pub vector: Option<std::sync::Arc<[u8]>>,
}

impl DataFile {
    pub fn row_count(&self) -> Result<u64> {
        { self.rows }.with_context(|| format!("{} has no row count", self.file.path))
    }
}

/// The data files, the files that list their deleted rows and the profile.
pub fn table_files(scans: &Tables, resource: &Map<String, Value>) -> Result<Vec<StoredFile>> {
    let data = scan(
        scans,
        resource["name"].as_str().context("missing table name")?,
    )?
    .iter()
    .cloned()
    .flat_map(|data| {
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
pub fn all_files(manifest: &Snapshot) -> Result<Vec<StoredFile>> {
    let mut all = document_files(manifest)?;
    for table in tables(manifest)? {
        all.extend(table_files(&manifest.tables, &table)?);
    }
    all.extend(catalog_file(manifest)?);
    Ok(all)
}

/// The hashes of the files that a commit refers to, by path.
pub fn hashes(manifest: &Snapshot) -> Result<HashMap<String, String>> {
    let files = all_files(manifest)?.into_iter();
    Ok(files.filter_map(|f| Some((f.path, f.hash?))).collect())
}

pub fn all_paths(manifest: &Snapshot) -> Result<BTreeSet<String>> {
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
    fn columns_of_release_candidates_get_roles() {
        let fields = |fields: Value| {
            let manifest = json!({"$schema": MANIFEST_SCHEMA,
                "resources": [{"name": "main.t", "schema": {"fields": fields}}]});
            let mut manifest = normalize_manifest(manifest.as_object().unwrap().clone());
            manifest["resources"][0]["schema"]["fields"].take()
        };
        let current = json!([
            {"name": "a", "fdl:entity": "x", "fdl:role": "entity"},
            {"name": "b", "fdl:role": "category"},
            {"name": "c", "fdl:granularity": "year", "fdl:role": "time"},
            {"name": "d", "fdl:role": "time"},
            {"name": "e"},
            {"name": "f", "fdl:unit": "JPY", "fdl:role": "measure"}
        ]);
        let earlier = json!([
            {"name": "a", "fdl:entity": "x", "fdl:dimension": "categorical"},
            {"name": "b", "fdl:dimension": "categorical"},
            {"name": "c", "fdl:granularity": "year"},
            {"name": "d", "fdl:dimension": "time"},
            {"name": "e"},
            {"name": "f", "fdl:unit": "JPY", "fdl:role": "measure"}
        ]);
        assert_eq!(fields(earlier), current);
        assert_eq!(fields(current.clone()), current);
    }

    #[test]
    fn distinguishes_tables_with_path_from_documents() {
        let mut table = json!({
            "name": "main.sales",
            "type": "table",
            "path": ["tables/main/sales/a.parquet"],
            "schema": {"fields": []},

        });
        let doc = json!({
            "name": "README.md",
            "path": "assets/0000"
        });
        assert!(is_document(doc.as_object().unwrap()));
        let table = table.as_object_mut().unwrap();
        assert!(!is_document(table));
        let mut scans = Tables::from([("main.sales".into(), vec![])]);
        assert!(table_files(&scans, table).unwrap().is_empty());
        // Such a table must not look like one with no data, whose files could be deleted.
        scans.clear();
        assert!(!is_document(table));
        assert!(table_files(&scans, table).is_err());
    }
}
