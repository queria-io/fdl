//! Collect and validate the same inputs for check and commit.

use crate::disk::slashed;
use crate::manifest::{SCHEMAS, qualified};
use crate::project::{Project, SOURCE};
use anyhow::{Context, Result, bail};
pub use documents::Document;
use documents::Documents;
pub use rules::describes;
use serde_json::{Map, Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    path::{Path, PathBuf},
    process::Command,
};

mod constraints;
pub(crate) use constraints::{drop_unfit_keys, validate_keys};
mod dbt;
mod documents;
mod rules;

type Object = Map<String, Value>;
type Records = BTreeMap<String, Value>;

#[derive(Default)]
struct Report {
    errors: Vec<String>,
    warnings: Vec<String>,
}
impl Report {
    fn validate(&mut self, kind: &str, record: &Value, origin: &str) {
        let mut errors = vec![];
        let mut warnings = vec![];
        rules::validate(kind, record, &mut errors, &mut warnings);
        self.errors
            .extend(errors.into_iter().map(|s| format!("{origin}{s}")));
        self.warnings
            .extend(warnings.into_iter().map(|s| format!("{origin}{s}")));
    }
    fn finish(self) -> Result<()> {
        for w in self.warnings {
            eprintln!("warning: {w}");
        }
        if !self.errors.is_empty() {
            bail!("{}", self.errors.join("\n"))
        }
        Ok(())
    }
}

pub struct Checked {
    suggestions: Vec<String>,
    dataset: Value,
    schemas: Records,
    table_descriptions: Records,
    pub tables: crate::manifest::Tables,
    guides: BTreeSet<String>,
    pub documents: Vec<Document>,
    /// Data files that the source names and that are not here, as in a checkout
    /// from Git.
    pub missing: Vec<String>,
}

fn array(v: &Value) -> &[Value] {
    v.as_array().map_or(&[], Vec::as_slice)
}

impl Checked {
    pub fn preview(&self) {
        println!("table\ttitle\tcolumns\tdescribed\tguide");
        let language = self.dataset["language"].as_str().unwrap_or("und");
        for resource in array(&self.dataset["resources"]) {
            let name = qualified(resource["name"].as_str().unwrap());
            let table = &self.table_descriptions[&name];
            let title = table["title"]
                .get(language)
                .or_else(|| table["title"].as_object()?.values().next())
                .and_then(Value::as_str)
                .unwrap_or("-");
            let n = array(&resource["schema"]["fields"]).len();
            let described = array(&table["columns"])
                .iter()
                .filter(|c| c.get("description").is_some())
                .count();
            let guide = if self.guides.contains(&name) {
                "yes"
            } else {
                "no"
            };
            println!("{name}\t{title}\t{n}\t{described}\t{guide}");
        }
        for line in &self.suggestions {
            println!("{line}");
        }
    }

    /// Qualified names of the tables that listings show.
    fn visible(&self) -> BTreeSet<String> {
        let shown = |(name, table): &(&String, &Value)| {
            let schema = name.split_once('.').and_then(|(s, _)| self.schemas.get(s));
            !hidden(&self.dataset, schema, table, self.guides.contains(*name))
        };
        self.table_descriptions
            .iter()
            .filter(shown)
            .map(|(name, _)| name.clone())
            .collect()
    }

    /// Without a license, nobody but the author may be allowed to reuse a table.
    fn unlicensed(&self) -> Option<String> {
        if !array(&self.dataset["licenses"]).is_empty() {
            return None;
        }
        let visible = self.visible();
        let tables: Vec<_> = { visible.iter() }
            .filter(|name| array(&self.table_descriptions[*name]["licenses"]).is_empty())
            .map(String::as_str)
            .collect();
        match tables.len() {
            0 => None,
            n if n == visible.len() => {
                Some(format!("{SOURCE}/licenses: the dataset has no license"))
            }
            _ => Some(format!(
                "{SOURCE}/licenses: no license for {}",
                tables.join(", ")
            )),
        }
    }

    pub fn manifest(self) -> Result<Object> {
        let visible = self.visible();
        let mut dataset = self.dataset;
        let tables = self.table_descriptions;
        let schemas_map = self.schemas;

        // Collect all real BCP 47 tags used anywhere in descriptions or guide translations.
        let explicit_lang = dataset
            .get("language")
            .and_then(Value::as_str)
            .map(str::to_owned);
        let mut all_tags = BTreeSet::new();
        let mut has_und = false;
        let mut scan_obj = |v: &Value| {
            for key in ["title", "description", "keywords", "synonyms", "unit"] {
                if let Some(map) = v.get(key).and_then(Value::as_object) {
                    for lang in map.keys() {
                        if lang == "und" {
                            has_und = true;
                        } else {
                            all_tags.insert(lang.clone());
                        }
                    }
                }
            }
        };
        scan_obj(&dataset);
        for entity in array(&dataset["entities"]) {
            scan_obj(entity);
        }
        for s in schemas_map.values() {
            scan_obj(s);
        }
        for t in tables.values() {
            scan_obj(t);
            for col in array(&t["columns"]) {
                scan_obj(col);
            }
        }
        for doc in &self.documents {
            if let Some((_, lang)) = &doc.translation {
                all_tags.insert(lang.clone());
            }
        }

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
                langs.extend(all_tags.iter().cloned());
                ("und".to_owned(), Some(langs))
            }
            None => {
                let langs: Vec<_> = all_tags.into_iter().collect();
                (langs[0].clone(), Some(langs))
            }
        };

        let root = dataset.as_object_mut().unwrap();
        // Canonicalize legacy fdl:id -> id.
        if !root.contains_key("id")
            && let Some(id) = root.shift_remove("fdl:id")
        {
            root.insert("id".into(), id);
        }
        // Documents and source-only keys do not belong in the manifest root.
        for key in [
            "language",
            "fdl:undescribed",
            "image",
            "documents",
            "fdl:upstreams",
            crate::manifest::DEPENDENCIES,
            crate::manifest::DEFINITIONS,
        ] {
            root.shift_remove(key);
        }
        split_multilingual(root, &default_lang, "keywords");
        if let Some(langs) = languages {
            root.insert("languages".into(), json!(langs));
        }
        rename_key(root, "repository", "fdl:repository");
        rename_key(root, "update_frequency", "fdl:updateFrequency");
        rename_key(root, "temporal_coverage", "fdl:temporalCoverage");
        rename_key(root, "spatial_coverage", "fdl:spatialCoverage");
        rename_key(root, "annotations", "fdl:annotations");
        if let Some(licenses) = root.shift_remove("licenses") {
            root.insert("licenses".into(), normalize_licenses(licenses));
        }
        if let Some(sources) = root.shift_remove("sources") {
            root.insert("sources".into(), normalize_sources(sources));
        }
        if let Some(contributors) = root.shift_remove("contributors") {
            root.insert("contributors".into(), normalize_contributors(contributors));
        }
        if let Some(mut entities) = root.shift_remove("entities") {
            for entity in entities.as_array_mut().into_iter().flatten() {
                if let Some(obj) = entity.as_object_mut() {
                    split_multilingual(obj, &default_lang, crate::manifest::KEYWORDS);
                    rename_key(obj, "former_names", "fdl:formerNames");
                }
            }
            root.insert(crate::manifest::ENTITIES.into(), entities);
        }

        let schemas: Vec<_> = schemas_map
            .into_iter()
            .map(|(name, record)| described_schema(name, record, &default_lang))
            .collect();
        if !schemas.is_empty() {
            root.insert(SCHEMAS.into(), json!(schemas));
        }
        let resources = dataset["resources"]
            .as_array_mut()
            .context("missing resources")?;
        for r in resources.iter_mut() {
            let name = qualified(r["name"].as_str().unwrap());
            let mut description = tables[&name].as_object().unwrap().clone();
            description.shift_remove("table");
            description.shift_remove("documents");
            description.shift_remove("materialized");
            description.shift_remove("primary_key");
            r.as_object_mut().unwrap().shift_remove("columns");
            r.as_object_mut().unwrap().shift_remove("primary_key");
            if let Some(columns) = description.shift_remove("columns") {
                let fields = r["schema"]["fields"]
                    .as_array_mut()
                    .context("missing fields")?;
                for col in array(&columns) {
                    if let Some(field) = fields.iter_mut().find(|f| f["name"] == col["name"]) {
                        let field_obj = field.as_object_mut().unwrap();
                        field_obj.extend(col.as_object().unwrap().clone());
                    }
                }
            }
            if let Some(fields) = r["schema"]["fields"].as_array_mut() {
                for field in fields {
                    if let Some(f) = field.as_object_mut() {
                        normalize_field_object(f, &default_lang);
                    }
                }
            }
            let r = r.as_object_mut().unwrap();
            r.insert("name".into(), json!(name));
            r.insert("type".into(), json!("table"));
            r.insert("format".into(), json!("parquet"));
            r.insert("mediatype".into(), json!("application/vnd.apache.parquet"));
            r.extend(description);
            split_multilingual(r, &default_lang, crate::manifest::KEYWORDS);
            if let Some(licenses) = r.shift_remove("licenses") {
                r.insert("licenses".into(), normalize_licenses(licenses));
            }
            if let Some(sources) = r.shift_remove("sources") {
                r.insert("sources".into(), normalize_sources(sources));
            }
            rename_key(r, "temporal_coverage", "fdl:temporalCoverage");
            rename_key(r, "spatial_coverage", "fdl:spatialCoverage");
            rename_key(r, "relations", crate::manifest::RELATIONS);
            rename_key(r, "metrics", "fdl:metrics");
            rename_key(r, "annotations", "fdl:annotations");
            rename_key(r, "source_path", crate::manifest::SOURCE_PATH);
            rules::check_table_keys(r)?;
            // Settled here, so that readers need not know the rules.
            r.shift_remove("hidden");
            r.shift_remove(crate::manifest::HIDDEN);
            if !visible.contains(&name) {
                r.insert(crate::manifest::HIDDEN.into(), json!(true));
            }
        }
        Ok(dataset.as_object().unwrap().clone())
    }
}

fn rename_key(obj: &mut Object, from: &str, to: &str) {
    if let Some(value) = obj.shift_remove(from) {
        obj.insert(to.into(), value);
    }
}

fn split_multilingual(obj: &mut Object, default_lang: &str, keywords_key: &str) {
    let mut translations: BTreeMap<String, Object> = BTreeMap::new();
    for (src, dst, trans_key) in [
        ("title", "title", "title"),
        ("description", "description", "description"),
        ("keywords", keywords_key, "keywords"),
        ("synonyms", "fdl:synonyms", "synonyms"),
        ("unit", "fdl:unit", "unit"),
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
        let map: Object = translations
            .into_iter()
            .map(|(lang, fields)| (lang, Value::Object(fields)))
            .collect();
        obj.insert(crate::manifest::TRANSLATIONS.into(), Value::Object(map));
    }
}

fn normalize_field_object(f: &mut Object, default_lang: &str) {
    split_multilingual(f, default_lang, crate::manifest::KEYWORDS);
    rename_key(f, "entity", crate::manifest::ENTITY);
    rename_key(f, "role", crate::manifest::ROLE);
    rename_key(f, "form", "fdl:form");
    rename_key(f, "aggregate", "fdl:aggregate");
    rename_key(f, "granularity", "fdl:granularity");
    rename_key(f, "asset", crate::manifest::ASSET_FIELD);
    rename_key(f, "annotations", "fdl:annotations");
}

fn normalize_licenses(value: Value) -> Value {
    let Some(list) = value.as_array() else {
        return value;
    };
    let out: Vec<Value> = list
        .iter()
        .map(|entry| {
            let Some(obj) = entry.as_object() else {
                return entry.clone();
            };
            let mut out = Object::new();
            if let Some(id) = obj.get("id") {
                out.insert("name".into(), id.clone());
            } else if let Some(name) = obj.get("name") {
                out.insert("name".into(), name.clone());
            }
            if let Some(title) = obj.get("title") {
                out.insert("title".into(), title.clone());
            }
            if let Some(url) = obj.get("url").or_else(|| obj.get("path")) {
                out.insert("path".into(), url.clone());
            }
            for (src, dst) in [
                ("commercial_use", "fdl:commercialUse"),
                ("share_alike", "fdl:shareAlike"),
                ("attribution_required", "fdl:attributionRequired"),
            ] {
                if let Some(v) = obj.get(src).or_else(|| obj.get(dst)) {
                    out.insert(dst.into(), v.clone());
                }
            }
            Value::Object(out)
        })
        .collect();
    Value::Array(out)
}

fn normalize_sources(value: Value) -> Value {
    let Some(list) = value.as_array() else {
        return value;
    };
    let out: Vec<Value> = list
        .iter()
        .map(|entry| {
            let Some(obj) = entry.as_object() else {
                return entry.clone();
            };
            let mut out = Object::new();
            if let Some(id) = obj.get("id").or_else(|| obj.get("fdl:id")) {
                out.insert("fdl:id".into(), id.clone());
            }
            if let Some(title) = obj.get("title") {
                out.insert("title".into(), title.clone());
            }
            if let Some(url) = obj.get("url").or_else(|| obj.get("path")) {
                out.insert("path".into(), url.clone());
            }
            Value::Object(out)
        })
        .collect();
    Value::Array(out)
}

fn normalize_contributors(value: Value) -> Value {
    let Some(list) = value.as_array() else {
        return value;
    };
    let out: Vec<Value> = list
        .iter()
        .map(|entry| {
            let Some(obj) = entry.as_object() else {
                return entry.clone();
            };
            let mut out = Object::new();
            if let Some(id) = obj.get("id").or_else(|| obj.get("fdl:id")) {
                out.insert("fdl:id".into(), id.clone());
            }
            if let Some(title) = obj.get("title") {
                out.insert("title".into(), title.clone());
            }
            if let Some(url) = obj.get("url").or_else(|| obj.get("path")) {
                out.insert("path".into(), url.clone());
            }
            if let Some(roles) = obj.get("roles") {
                out.insert("roles".into(), roles.clone());
            }
            Value::Object(out)
        })
        .collect();
    Value::Array(out)
}

fn described_schema(name: String, mut record: Value, default_lang: &str) -> Value {
    let record = record.as_object_mut().unwrap();
    record.shift_remove("schema");
    record.shift_remove("documents");
    split_multilingual(record, default_lang, crate::manifest::KEYWORDS);
    rename_key(record, "hidden", crate::manifest::HIDDEN);
    rename_key(record, "annotations", "fdl:annotations");
    let mut schema = Object::new();
    schema.insert("name".into(), json!(name));
    schema.append(record);
    Value::Object(schema)
}

/// Whether listings leave a table out. Hidden tables stay queryable.
fn hidden(dataset: &Value, schema: Option<&Value>, table: &Value, guide: bool) -> bool {
    let schema_hidden = schema.and_then(|schema| schema["hidden"].as_bool());
    // Physical relations without an author description stay queryable.
    let described = guide
        || table.as_object().is_some_and(|o| {
            o.keys()
                .any(|k| !matches!(k.as_str(), "table" | "materialized" | "source_path"))
        });
    // A hidden schema hides every table, even an explicitly visible one.
    schema_hidden == Some(true)
        || table["hidden"]
            .as_bool()
            .or(schema_hidden)
            .unwrap_or(dataset["fdl:undescribed"] == "hidden" && !described)
}

/// The description files, each once, with symbolic links followed. A file in the
/// dataset directory goes by its own path rather than by that of a link to it.
fn description_files(root: &Path) -> Result<Vec<PathBuf>> {
    let mut files = vec![];
    let mut links = BTreeSet::new();
    let mut seen = BTreeSet::new();
    walk(root, Path::new(""), &mut files, &mut links, &mut seen)?;
    while let Some(link) = links.pop_first() {
        let Ok(target) = root.join(&link).canonicalize() else {
            continue;
        };
        // A folder that holds the dataset also holds what is not part of it.
        if root.starts_with(&target) {
            continue;
        }
        if target.is_dir() {
            walk(root, &link, &mut files, &mut links, &mut seen)?;
        } else if described(&link) && described(&target) && seen.insert(target) {
            files.push(link);
        }
    }
    files.sort();
    Ok(files)
}

fn described(path: &Path) -> bool {
    let name = path.to_string_lossy();
    name.ends_with(".fdl.yml") || name.ends_with(".fdl.md")
}

fn walk(
    root: &Path,
    dir: &Path,
    files: &mut Vec<PathBuf>,
    links: &mut BTreeSet<PathBuf>,
    seen: &mut BTreeSet<PathBuf>,
) -> Result<()> {
    if !seen.insert(root.join(dir).canonicalize()?) {
        return Ok(());
    }
    for entry in fs::read_dir(root.join(dir))? {
        let entry = entry?;
        let path = dir.join(entry.file_name());
        let kind = entry.file_type()?;
        if kind.is_file() {
            if described(&path) && seen.insert(root.join(&path).canonicalize()?) {
                files.push(path);
            }
            continue;
        }
        let name = entry.file_name();
        let name = name.to_string_lossy();
        if name.starts_with('.')
            || matches!(
                name.as_ref(),
                "target" | "dbt_packages" | "node_modules" | "tables"
            )
        {
            continue;
        }
        if kind.is_dir() {
            walk(root, &path, files, links, seen)?;
        } else if kind.is_symlink() {
            links.insert(path);
        }
    }
    Ok(())
}

/// The top directory of the Git repository that holds the dataset.
fn repository(root: &Path) -> Option<PathBuf> {
    let mut git = Command::new("git");
    git.current_dir(root).args(["rev-parse", "--show-toplevel"]);
    let out = git.output().ok().filter(|out| out.status.success())?;
    let path = String::from_utf8(out.stdout).ok()?;
    Path::new(path.trim_end_matches(['\r', '\n']))
        .canonicalize()
        .ok()
}

fn parse(text: &str, markdown: bool) -> Result<(Value, Option<&str>)> {
    let (yaml, guide) = if markdown {
        let rest = text
            .strip_prefix("---\n")
            .context("line 1: expected YAML front matter")?;
        let end = rest
            .split_inclusive('\n')
            .scan(0, |offset, line| {
                let start = *offset;
                *offset += line.len();
                Some((start, line))
            })
            .find(|(_, line)| line.trim_end() == "---")
            .context("line 1: unterminated YAML front matter")?;
        let body = &rest[end.0 + end.1.len()..];
        (
            &text[..4 + end.0],
            (!body.trim().is_empty()).then_some(body),
        )
    } else {
        (text, None)
    };
    let parsed: serde_yaml::Value = serde_yaml::from_str(yaml)?;
    Ok((serde_json::to_value(parsed)?, guide))
}

#[derive(Default)]
struct Sources {
    schemas: Records,
    tables: Records,
    spelling: BTreeMap<String, String>,
    origins: BTreeMap<(String, String), String>,
    documents: Documents,
    missing: Vec<String>,
    report: Report,
}

impl Sources {
    fn insert(&mut self, mut value: Value, origin: &str, dbt: bool, guide: Option<&str>) {
        let (kind, target) = match (value.get("table"), value.get("schema")) {
            (Some(t), None) => ("table", t.as_str()),
            (None, Some(s)) => ("schema", s.as_str()),
            _ => {
                self.report
                    .errors
                    .push(format!("{origin}: specify exactly one of table or schema"));
                return;
            }
        };
        let Some(raw) = target.map(str::to_owned) else {
            self.report
                .errors
                .push(format!("{origin}/{kind}: expected a string"));
            return;
        };
        let name = self
            .spelling
            .get(&raw.to_lowercase())
            .cloned()
            .unwrap_or(raw);
        if kind == "table" {
            if let Some(cols) = value.get_mut("columns").and_then(Value::as_array_mut) {
                for col in cols {
                    if let Some(c) = col["name"].as_str()
                        && let Some(actual) =
                            self.spelling.get(&format!("{name}.{c}").to_lowercase())
                    {
                        col["name"] = json!(actual);
                    }
                }
            }
            if let Some(keys) = value.get_mut("primary_key").and_then(Value::as_array_mut) {
                for key in keys {
                    if let Some(c) = key.as_str()
                        && let Some(actual) =
                            self.spelling.get(&format!("{name}.{c}").to_lowercase())
                    {
                        *key = json!(actual);
                    }
                }
            }
            constraints::normalize(&mut value, &name, &self.spelling);
            if let Some(relations) = value.get_mut("relations").and_then(Value::as_array_mut) {
                for relation in relations {
                    for end in ["subject", "object"] {
                        if let Some(c) = relation[end].as_str()
                            && let Some(actual) =
                                self.spelling.get(&format!("{name}.{c}").to_lowercase())
                        {
                            relation[end] = json!(actual);
                        }
                    }
                }
            }
        }
        let mut validation = value.clone();
        if dbt {
            for key in ["materialized", "source_path"] {
                validation.as_object_mut().unwrap().remove(key);
            }
        }
        self.report.validate(kind, &validation, origin);
        if let Some(text) = guide {
            self.documents.guide(
                &name,
                Path::new(origin),
                Some(text),
                origin,
                &mut self.report,
            );
        }
        self.documents.list(&name, &value, origin, &mut self.report);
        let records = if kind == "table" {
            &mut self.tables
        } else {
            &mut self.schemas
        };
        let record = records
            .entry(name.clone())
            .or_insert_with(|| json!({(kind):name}));

        for (i, col) in array(&value["columns"]).iter().enumerate() {
            if let Some(column) = col["name"].as_str() {
                self.origins
                    .entry((name.clone(), format!("column/{column}")))
                    .or_insert_with(|| format!("{origin}/columns/{i}/name"));
            }
        }
        for (key, _) in constraints::KEYS {
            if let Some(list) = value.as_object_mut().unwrap().remove(key) {
                for (i, item) in array(&list).iter().enumerate() {
                    let sig = constraints::signature(item, &name);
                    let location = format!("{origin}/{key}/{i}");
                    if let Some(first) = self
                        .origins
                        .insert((name.clone(), format!("{key}/{sig}")), location.clone())
                    {
                        self.report
                            .errors
                            .push(format!("{location}: duplicate {name}.{key} (also {first})"));
                    }
                    record
                        .as_object_mut()
                        .unwrap()
                        .entry(key)
                        .or_insert_with(|| json!([]))
                        .as_array_mut()
                        .unwrap()
                        .push(item.clone());
                }
            }
        }
        let mut insert =
            |obj: &mut Value, key: &str, field: &Value, path: String, location: String| {
                let first = self
                    .origins
                    .entry((name.clone(), path))
                    .or_insert_with(|| location.clone());
                if obj.get(key).is_some() {
                    self.report
                        .errors
                        .push(format!("{location}: duplicate {name}.{key} (also {first})"));
                } else {
                    obj[key] = field.clone();
                }
            };
        let fields = value.as_object_mut().unwrap();
        fields.remove("$schema");
        fields.remove(kind);
        if let Some(columns) = fields.remove("columns") {
            let list = record
                .as_object_mut()
                .unwrap()
                .entry("columns")
                .or_insert_with(|| json!([]))
                .as_array_mut()
                .unwrap();
            for (i, col) in array(&columns).iter().enumerate() {
                let Some(column) = col["name"].as_str() else {
                    continue;
                };
                let idx = list
                    .iter()
                    .position(|c| c["name"] == column)
                    .unwrap_or_else(|| {
                        list.push(json!({"name":column}));
                        list.len() - 1
                    });
                for (k, v) in col.as_object().unwrap() {
                    if k != "name" {
                        insert(
                            &mut list[idx],
                            k,
                            v,
                            format!("columns/{column}/{k}"),
                            format!("{origin}/columns/{i}/{k}"),
                        );
                    }
                }
            }
        }
        for (k, v) in fields.iter() {
            insert(record, k, v, k.clone(), format!("{origin}/{k}"));
        }
        self.origins
            .entry((name.clone(), kind.to_owned()))
            .or_insert_with(|| format!("{origin}/{kind}"));
    }

    fn files(&mut self, root: &Path) -> Result<()> {
        let paths = description_files(root)?;
        if let Err(e) = dbt::check_ignore(root, &paths) {
            self.report.errors.push(format!("dbt_project.yml: {e:#}"));
        }
        for path in paths {
            let origin = path.display().to_string();
            let text = match fs::read_to_string(root.join(&path)) {
                Ok(s) => s.replace("\r\n", "\n"),
                Err(e) => {
                    self.report.errors.push(format!("{origin}: {e}"));
                    continue;
                }
            };
            match parse(&text, origin.ends_with(".md")) {
                Ok((v, guide)) => {
                    // Preserve line numbers when checking links in Markdown bodies.
                    let body = guide.map(|g| {
                        format!(
                            "{}{}",
                            "\n".repeat(text[..text.len() - g.len()].matches('\n').count()),
                            g
                        )
                    });
                    self.insert(v, &origin, false, body.as_deref());
                }
                Err(e) => self.report.errors.push(format!("{origin}: {e:#}")),
            }
        }
        Ok(())
    }

    fn dbt(&mut self, root: &Path, config: &Value, dataset: &Value) -> Option<Value> {
        let path = config["manifest"].as_str()?;
        let result = (|| -> Result<Value> {
            let full = root.join(path).canonicalize()?;
            if !full.starts_with(root) {
                bail!("manifest outside project")
            }
            Ok(serde_json::from_slice(&fs::read(full)?)?)
        })();
        match result {
            Ok(manifest) => {
                let mut errors = vec![];
                let mut warnings = vec![];
                let repository = repository(root);
                for (where_, mut v) in dbt::extract(
                    &manifest,
                    &mut errors,
                    &mut warnings,
                    config["import_constraints"] == true,
                    dataset,
                ) {
                    // dbt gives the path in its project. Readers look for it in the repository,
                    // whose pages do not follow a linked folder.
                    if let Some(source) = v["source_path"].as_str()
                        && let Some(top) = &repository
                        && let Ok(file) = root.join(source).canonicalize()
                        && let Some(file) = file.strip_prefix(top).ok().map(slashed)
                    {
                        v["source_path"] = json!(file);
                    }
                    self.insert(v, &format!("{path}#{where_}"), true, None);
                }
                self.report
                    .errors
                    .extend(errors.into_iter().map(|e| format!("{path}: {e}")));
                self.report
                    .warnings
                    .extend(warnings.into_iter().map(|e| format!("{path}: {e}")));
                return Some(manifest);
            }
            Err(e) => self
                .report
                .errors
                .push(format!("{SOURCE}/fdl:dbt/manifest: {path}: {e:#}")),
        }
        None
    }
}

/// Extract only author-supplied descriptions, before a catalog can replace the
/// source fields with actual column names and types.
fn inline(source: &Value, sources: &mut Sources) {
    for (i, r) in array(&source["resources"]).iter().enumerate() {
        let label = format!("{SOURCE}/resources/{i}");
        let Some(name) = r["name"].as_str() else {
            sources
                .report
                .errors
                .push(format!("{label}/name: missing resource name"));
            continue;
        };
        let mut desc = json!({"table":qualified(name)});
        for (k, v) in r.as_object().unwrap() {
            if !matches!(
                k.as_str(),
                "name"
                    | "schema"
                    | "path"
                    | "type"
                    | "format"
                    | "mediatype"
                    | "encoding"
                    | "bytes"
                    | "hash"
                    | "dialect"
                    | "profile"
                    | "data"
            ) && !k.starts_with("fdl:")
            {
                desc[k] = v.clone();
            }
        }
        let mut columns = vec![];
        for f in array(&r["schema"]["fields"]) {
            let Some(obj) = f.as_object() else { continue };
            let mut col = json!({"name":f["name"]});
            for (k, v) in obj {
                if !matches!(
                    k.as_str(),
                    "name"
                        | "type"
                        | "format"
                        | "constraints"
                        | "bareNumber"
                        | "decimalChar"
                        | "groupChar"
                        | "missingValues"
                        | "trueValues"
                        | "falseValues"
                ) && !k.starts_with("fdl:")
                {
                    col[k] = v.clone();
                }
            }
            if col.as_object().unwrap().len() > 1 {
                columns.push(col);
            }
        }
        if !columns.is_empty() {
            if let Some(existing) = desc.get_mut("columns").and_then(Value::as_array_mut) {
                existing.extend(columns);
            } else {
                desc["columns"] = Value::Array(columns);
            }
        }
        constraints::inline(r, &mut desc, &label, &mut sources.report);
        if let Some(pk) = r["schema"].get("primaryKey") {
            if desc.get("primary_key").is_some() {
                sources.report.errors.push(format!(
                    "{label}/primary_key: duplicate of {label}/schema/primaryKey"
                ));
            }
            desc["primary_key"] = if pk.is_string() {
                json!([pk])
            } else {
                pk.clone()
            };
        }
        if desc.as_object().unwrap().len() > 1 {
            sources.insert(desc, &label, false, None);
        }
    }
}

impl Sources {
    fn check_targets(
        &mut self,
        root: &Path,
        dataset: &Value,
        input: Option<&crate::manifest::Tables>,
    ) {
        let mut names = BTreeSet::new();
        let mut schemas = BTreeSet::new();
        for (i, r) in array(&dataset["resources"]).iter().enumerate() {
            let Some(name) = r["name"].as_str().map(qualified) else {
                continue;
            };
            let label = format!("{SOURCE}/resources/{i}");
            self.report.validate("resource", r, &label);
            let (schema, table_name) = name.split_once('.').unwrap();
            for (kind, value) in [("schema", schema), ("table", table_name)] {
                if !crate::project::identifier(value) {
                    self.report.errors.push(format!(
                        "{label}/name: invalid {kind} name {value:?} in {name:?}, expected [a-z_][a-z0-9_]*"
                    ));
                }
            }
            if !names.insert(name.clone()) {
                self.report
                    .errors
                    .push(format!("{label}: duplicate table {name}"));
            }
            schemas.insert(schema.to_owned());
            // A source import requires a path. Check explicit paths even for metadata-only exports.
            if r.get("path").is_some() || input.is_some_and(|merged| !merged.contains_key(&name)) {
                match crate::manifest::paths(r.as_object().unwrap()) {
                    Ok(paths) => {
                        for path in paths {
                            if !root.join(&path).is_file() {
                                self.missing
                                    .push(format!("{label}/path: missing file {path}"));
                            }
                        }
                    }
                    Err(e) => self.report.errors.push(format!("{label}/path: {e}")),
                }
            }
            let table = self.tables.entry(name.clone()).or_insert_with(|| json!({}));
            let fields = array(&r["schema"]["fields"]);
            for (i, c) in array(&table["columns"]).iter().enumerate() {
                let Some(column) = c["name"].as_str() else {
                    continue;
                };
                let field = fields.iter().find(|f| f["name"] == column);
                let at = self
                    .origins
                    .get(&(name.clone(), format!("column/{column}")))
                    .cloned()
                    .unwrap_or_else(|| format!("{label}/columns/{i}"));
                if let Some(field) = field {
                    if c["asset"] == true && field["type"] != "string" {
                        self.report.errors.push(format!(
                            "{at}: asset column {name}.{column} must be a string"
                        ));
                    }
                } else {
                    self.report
                        .errors
                        .push(format!("{at}: unknown column {name}.{column}"));
                }
            }
            for (i, key) in array(&table["primary_key"]).iter().enumerate() {
                let columns = array(&table["columns"]);
                if !columns.is_empty() && !columns.iter().any(|c| c["name"] == *key) {
                    let at = &self.origins[&(name.clone(), "primary_key".into())];
                    self.report
                        .warnings
                        .push(format!("{at}/{i}: {key} is not listed in columns"));
                }
                if !fields.iter().any(|f| f["name"] == *key) {
                    let at = &self.origins[&(name.clone(), "primary_key".into())];
                    self.report.errors.push(format!(
                        "{at}/{i}: unknown primary key column {key} on {name}"
                    ));
                }
            }
            let relations = array(&table["relations"]);
            for (i, relation) in relations.iter().enumerate() {
                let at = format!("{}/{i}", self.origins[&(name.clone(), "relations".into())]);
                if let Some(first) = relations[..i].iter().position(|r| r == relation) {
                    self.report.errors.push(format!(
                        "{at}: duplicate relation (also /relations/{first})"
                    ));
                }
                for end in ["subject", "object"] {
                    let Some(column) = relation[end].as_str() else {
                        continue;
                    };
                    if !fields.iter().any(|f| f["name"] == column) {
                        self.report
                            .errors
                            .push(format!("{at}/{end}: unknown column {name}.{column}"));
                    } else if !array(&table["columns"])
                        .iter()
                        .any(|c| c["name"] == column && c["entity"].is_string())
                    {
                        self.report
                            .errors
                            .push(format!("{at}/{end}: column {name}.{column} has no entity"));
                    }
                }
                if relation["subject"].is_string() && relation["subject"] == relation["object"] {
                    self.report
                        .errors
                        .push(format!("{at}: subject and object are the same column"));
                }
            }
        }
        for (i, entity) in array(&dataset["entities"]).iter().enumerate() {
            let register = &entity["register"];
            let at = format!("{SOURCE}/entities/{i}/register");
            let Some(name) = register["table"].as_str() else {
                continue;
            };
            let Some(resource) = array(&dataset["resources"])
                .iter()
                .find(|r| r["name"].as_str().map(qualified).as_deref() == Some(name))
            else {
                self.report
                    .errors
                    .push(format!("{at}/table: unknown table {name}"));
                continue;
            };
            let fields = array(&resource["schema"]["fields"]);
            for key in ["column", "label"] {
                if let Some(column) = register[key].as_str()
                    && !fields.iter().any(|f| f["name"] == column)
                {
                    self.report
                        .errors
                        .push(format!("{at}/{key}: unknown column {name}.{column}"));
                }
            }
            if let Some(column) = fields.iter().find(|f| f["name"] == register["column"])
                && !array(&self.tables[name]["columns"]).iter().any(|c| {
                    c["name"] == column["name"]
                        && c["entity"] == entity["name"]
                        && c["form"].is_null()
                })
            {
                self.report.errors.push(format!(
                    "{at}/column: column {name}.{} does not have the identifiers of {}",
                    column["name"].as_str().unwrap_or_default(),
                    entity["name"].as_str().unwrap_or_default()
                ));
            }
        }
        for (kind, records, actual) in [
            ("table", &self.tables, &names),
            ("schema", &self.schemas, &schemas),
        ] {
            for key in records.keys().filter(|key| !actual.contains(*key)) {
                let at = &self.origins[&(key.clone(), kind.into())];
                self.report
                    .errors
                    .push(format!("{at}: unknown {kind} {key}"));
            }
        }
    }
}

pub fn check_manifest(manifest: &Value) -> Result<()> {
    for r in array(&manifest["resources"])
        .iter()
        .filter(|r| crate::manifest::is_table(r))
    {
        rules::check_table_keys(r.as_object().unwrap())?;
    }
    let mut report = Report::default();
    report.validate("manifest", manifest, SOURCE);
    report.finish()
}

pub fn check_lockfile(lockfile: &Value) -> Result<()> {
    let mut report = Report::default();
    report.validate("lock", lockfile, crate::project::LOCKFILE);
    report.finish()
}

/// With `published`, the tables are those of that manifest, not of the source.
pub fn read(project: &Project, published: Option<&Object>) -> Result<Checked> {
    load_with(project, published, false, false)
}

pub fn load(project: &Project, published: Option<&Object>, preview: bool) -> Result<Checked> {
    load_with(project, published, preview, false)
}

/// Load descriptions without requiring data files or a DuckLake catalog (`fdl export --meta-only`).
pub fn load_meta_only(project: &Project) -> Result<Checked> {
    load_with(project, None, false, true)
}

fn load_with(
    project: &Project,
    published: Option<&Object>,
    preview: bool,
    meta_only: bool,
) -> Result<Checked> {
    let root = project.root.canonicalize()?;
    let mut sources = Sources::default();
    let mut dataset = match project.source() {
        Ok(map) => Value::Object(map),
        Err(e) => {
            sources.report.errors.push(format!("{SOURCE}: {e:#}"));
            json!({})
        }
    };
    sources.report.validate("dataset", &dataset, SOURCE);
    if root.join("README.md").is_file() {
        sources.documents.guide(
            "",
            Path::new("README.md"),
            None,
            "README.md",
            &mut sources.report,
        );
    }
    sources
        .documents
        .list("", &dataset, SOURCE, &mut sources.report);
    let source = dataset.clone();
    let obj = dataset.as_object_mut().unwrap();
    obj.remove("fdl:publish");
    let mut merged = crate::manifest::Tables::default();
    let ducklake = obj.remove("fdl:ducklake");
    if let Some(published) = published {
        crate::parts::use_tables(obj, published)?;
    } else if !meta_only
        && let Some(config) = ducklake
        && let Err(e) = crate::ducklake::merge(&root, &config, obj, &mut merged)
    {
        sources
            .report
            .errors
            .push(format!("{SOURCE}/fdl:ducklake: {e:#}"));
    }
    for r in array(&dataset["resources"]) {
        if let Some(name) = r["name"].as_str().map(qualified) {
            let schema = name.split_once('.').unwrap().0;
            sources
                .spelling
                .insert(schema.to_lowercase(), schema.into());
            sources.spelling.insert(name.to_lowercase(), name.clone());
            for f in array(&r["schema"]["fields"]) {
                if let Some(col) = f["name"].as_str() {
                    sources
                        .spelling
                        .insert(format!("{name}.{col}").to_lowercase(), col.into());
                }
            }
        }
    }
    // Indexing would add a null to a dataset that defines none.
    let entities = dataset.get_mut("entities").and_then(Value::as_array_mut);
    for entity in entities.into_iter().flatten() {
        let Some(register) = entity.get_mut("register").and_then(Value::as_object_mut) else {
            continue;
        };
        let actual = |name: &str| sources.spelling.get(&name.to_lowercase()).cloned();
        let Some(table) = register
            .get("table")
            .and_then(Value::as_str)
            .and_then(actual)
        else {
            continue;
        };
        for key in ["column", "label"] {
            if let Some(column) = register.get(key).and_then(Value::as_str)
                && let Some(column) = actual(&format!("{table}.{column}"))
            {
                register.insert(key.into(), json!(column));
            }
        }
        register.insert("table".into(), json!(table));
    }
    inline(&source, &mut sources);
    sources.files(&root)?;
    let dbt = dataset
        .as_object_mut()
        .unwrap()
        .remove("fdl:dbt")
        .and_then(|config| {
            let manifest = sources.dbt(&root, &config, &dataset)?;
            preview.then_some((manifest, config["import_constraints"] == true))
        });
    // In `--meta-only` mode, synthesize stub resources for tables described in
    // `*.fdl.yml`, `*.fdl.md` or dbt when no physical data/catalog exists yet.
    if meta_only {
        let resources = dataset
            .as_object_mut()
            .unwrap()
            .entry("resources")
            .or_insert_with(|| json!([]))
            .as_array_mut()
            .unwrap();
        let existing: BTreeSet<String> = resources
            .iter()
            .filter_map(|r| r["name"].as_str().map(qualified))
            .collect();
        for (name, table) in &sources.tables {
            if existing.contains(name) {
                continue;
            }
            let fields: Vec<Value> = array(&table["columns"])
                .iter()
                .filter_map(|c| {
                    let col_name = c["name"].as_str()?;
                    Some(json!({ "name": col_name, "type": "any" }))
                })
                .collect();
            resources.push(json!({
                "name": name,
                "type": "table",
                "format": "parquet",
                "schema": { "fields": fields }
            }));
        }
    }
    // An empty DuckLake catalog is a failed build, not a dataset of definitions.
    // Without the README, the manifest would have no resources, which Data Packages need.
    let defines = !array(&dataset["entities"]).is_empty()
        && source.get("fdl:ducklake").is_none()
        && root.join("README.md").is_file();
    if !meta_only && array(&dataset["resources"]).is_empty() && !defines {
        sources.report.errors.push(format!(
            "{SOURCE}/resources: nothing to commit: add a table, or define `entities` and add README.md"
        ));
    }
    let input = (published.is_none() && !meta_only).then_some(&merged);
    sources.check_targets(&root, &dataset, input);
    let Sources {
        mut schemas,
        mut tables,
        documents,
        origins,
        missing,
        mut report,
        ..
    } = sources;
    let guides = tables
        .keys()
        .filter(|key| documents.has_guide(key))
        .cloned()
        .collect();
    let documents = documents.check(
        &root,
        schemas.keys().chain(tables.keys()).cloned(),
        &mut report,
    );
    let language = dataset["language"].as_str().unwrap_or("und").to_owned();
    rules::normalize("dataset", &mut dataset, &language);
    // Whether each entity of the dataset has a description here.
    let own: BTreeMap<_, _> = array(&dataset["entities"])
        .iter()
        .filter_map(|e| Some((e["name"].as_str()?, rules::describes(e))))
        .collect();
    let elsewhere = { source.as_object() }
        .map(|source| crate::upstream::defined(project, source, published))
        .transpose()
        .unwrap_or_else(|e| {
            report.errors.push(format!("{e:#}"));
            None
        })
        .unwrap_or_default();
    let mut unknown = BTreeMap::<String, usize>::new();
    let mut clashes = BTreeMap::new();
    for (kind, records) in [("schema", &mut schemas), ("table", &mut tables)] {
        for (name, v) in records.iter_mut() {
            rules::normalize(kind, v, &language);
            let errors = rules::roles(v);
            report
                .errors
                .extend(errors.into_iter().map(|e| format!("{name}{e}")));
            for (entity, columns) in rules::entities(v) {
                match elsewhere.get(entity) {
                    None if !own.contains_key(entity) => {
                        *unknown.entry(entity.to_owned()).or_default() += columns;
                    }
                    Some(datasets) if datasets.len() > 1 && own.get(entity) != Some(&true) => {
                        clashes.insert(entity.to_owned(), datasets);
                    }
                    _ => {}
                }
            }
        }
    }
    // Entities need no definition, so this only helps to find a misspelling.
    for (entity, columns) in unknown {
        eprintln!(
            "info: unknown entity {entity} ({columns} column{})",
            if columns == 1 { "" } else { "s" }
        );
    }
    for (entity, datasets) in clashes {
        report.errors.push(format!(
            "{SOURCE}/fdl:definitions: {} define the entity {entity}: keep one of them",
            datasets.join(" and ")
        ));
    }
    for key in ["licenses", "sources"] {
        let mut records = vec![(SOURCE, &mut dataset)];
        for (name, record) in &mut tables {
            if let Some(label) = origins.get(&(name.clone(), key.into())) {
                records.push((
                    label
                        .rsplit_once('/')
                        .map_or(label.as_str(), |(file, _)| file),
                    record,
                ));
            }
        }
        rules::resolve_key(key, &mut records, &mut report.errors, &mut report.warnings);
    }
    let mut checked = Checked {
        suggestions: vec![],
        dataset,
        schemas,
        table_descriptions: tables,
        tables: merged,
        guides,
        documents,
        missing,
    };
    report.warnings.extend(checked.unlicensed());
    report.finish()?;
    if !meta_only {
        constraints::apply(&mut checked.dataset, &mut checked.table_descriptions)?;
    } else {
        // Move primary_key / unique_keys / foreign_keys into schema without physical type checks.
        let Some(resources) = checked
            .dataset
            .get_mut("resources")
            .and_then(Value::as_array_mut)
        else {
            return Ok(checked);
        };
        for r in resources.iter_mut() {
            let qname = qualified(r["name"].as_str().unwrap());
            r["name"] = json!(qname);
            if let Some(table) = checked
                .table_descriptions
                .get_mut(&qname)
                .and_then(Value::as_object_mut)
            {
                if let Some(pk) = table.remove("primary_key") {
                    r["schema"]["primaryKey"] = pk;
                }
                for (key, standard) in constraints::KEYS {
                    if let Some(list) = table.remove(key) {
                        r["schema"][standard] = list;
                    }
                }
            }
        }
    }
    if preview {
        for r in array(&checked.dataset["resources"]) {
            for (_, key) in constraints::KEYS {
                for declaration in array(&r["schema"][key]) {
                    checked.suggestions.push(format!(
                        "declared\t{}\t{key}\t{declaration}",
                        r["name"].as_str().unwrap()
                    ));
                }
            }
        }
        if let Some((manifest, enabled)) = dbt {
            checked
                .suggestions
                .extend(dbt::candidates(&manifest, enabled, &checked.dataset));
        }
    }
    Ok(checked)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn fixture() -> (tempfile::TempDir, Project) {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path().to_owned();
        fs::write(root.join("data.parquet"), []).unwrap();
        let project = Project { root };
        let data = json!({"name":"test","resources":[{"name":"t","path":"data.parquet",
            "schema":{"fields":[{"name":"id","type":"integer"},{"name":"file","type":"string"}]}}]});
        project.write_source(data.as_object().unwrap()).unwrap();
        (dir, project)
    }
    fn errors(project: &Project) -> String {
        let err = read(project, None).err().expect("invalid descriptions");
        assert!(!project.root.join(".fdl").exists());
        format!("{err:#}")
    }
    #[test]
    fn explicit_visibility_takes_precedence() {
        let undescribed = json!({"materialized":"table","source_path":"t.sql"});
        let visible = json!({"hidden":false});
        let private = json!({"hidden":true});
        let by_default = json!({"fdl:undescribed":"hidden"});
        for (dataset, schema, table, guide, expected) in [
            (&json!({}), None, undescribed.clone(), false, false),
            (&by_default, None, undescribed.clone(), false, true),
            (&by_default, None, undescribed.clone(), true, false),
            (&by_default, None, json!({"hidden":false}), false, false),
            (&by_default, None, json!({"title":{"en":"T"}}), false, false),
            (&by_default, Some(&private), visible.clone(), false, true),
            (&by_default, Some(&visible), undescribed, false, false),
            (&by_default, Some(&visible), private.clone(), false, true),
        ] {
            assert_eq!(
                hidden(dataset, schema, &table, guide),
                expected,
                "{dataset} {schema:?} {table} {guide}"
            );
        }
    }
    #[test]
    fn a_visible_table_without_a_license_is_named() {
        let license = json!([{"id":"CC0-1.0"}]);
        let table = |licensed: bool, hidden: bool| {
            let mut table = json!({"hidden":hidden});
            if licensed {
                table["licenses"] = license.clone();
            }
            table
        };
        let unlicensed = |dataset: Value, a: Value, b: Value| {
            let checked = Checked {
                suggestions: vec![],
                dataset,
                schemas: Records::new(),
                tables: Default::default(),
                table_descriptions: Records::from([("main.a".into(), a), ("main.b".into(), b)]),
                guides: BTreeSet::new(),
                documents: vec![],
                missing: vec![],
            };
            checked.unlicensed()
        };
        let none = table(false, false);
        let all = unlicensed(json!({}), none.clone(), none.clone()).unwrap();
        assert!(all.ends_with("the dataset has no license"));
        let one = unlicensed(json!({"licenses":[]}), table(true, false), none.clone()).unwrap();
        assert!(one.ends_with("no license for main.b"));
        assert_eq!(
            unlicensed(json!({}), table(true, false), table(false, true)),
            None
        );
        assert_eq!(
            unlicensed(json!({"licenses":license}), none.clone(), none),
            None
        );
    }
    #[test]
    fn discovers_by_suffix_and_target_only() {
        let (_tmp, p) = fixture();
        for folder in [
            ".venv",
            ".git",
            ".hidden",
            "target",
            "node_modules",
            "dbt_packages",
            "tables",
        ] {
            let dir = p.root.join("nested").join(folder);
            fs::create_dir_all(&dir).unwrap();
            fs::write(dir.join("x.fdl.yml"), "garbage").unwrap();
        }
        fs::write(
            p.root.join("nested/a.fdl.md"),
            "---\r\ntable: main.t\r\n---\r\nGuide",
        )
        .unwrap();
        fs::write(p.root.join("b.fdl.yml"), "schema: main\ntitle: Example").unwrap();
        let checked = read(&p, None).unwrap();
        assert!(checked.guides.contains("main.t"));
        assert_eq!(checked.schemas["main"]["title"]["und"], "Example");
        for bad in ["---\ntable: main.t", "no front matter"] {
            assert!(parse(bad, true).is_err());
        }
        assert!(parse("title: x\ntitle: y", false).is_err());
    }

    /// A dataset in `sets/a` of a repository, whose `models` leads to a shared folder.
    // Windows lets only some accounts create symbolic links.
    #[cfg(unix)]
    fn linked() -> (tempfile::TempDir, Project) {
        let (tmp, _) = fixture();
        let top = tmp.path();
        let root = top.join("sets/a");
        fs::create_dir_all(root.join("own")).unwrap();
        fs::create_dir_all(top.join("models/mart")).unwrap();
        for file in ["datapackage.json", "data.parquet"] {
            fs::rename(top.join(file), root.join(file)).unwrap();
        }
        std::os::unix::fs::symlink("../../models", root.join("models")).unwrap();
        let mut git = Command::new("git");
        git.args(["init", "-q"]).current_dir(top);
        assert!(git.status().unwrap().success());
        let root = root.canonicalize().unwrap();
        (tmp, Project { root })
    }
    #[cfg(unix)]
    #[test]
    fn follows_linked_folders() {
        let (tmp, p) = linked();
        let top = tmp.path();
        fs::write(top.join("models/mart/t.fdl.yml"), "table: main.t").unwrap();
        fs::write(top.join("one.fdl.yml"), "schema: main").unwrap();
        fs::write(top.join("sets/other.fdl.yml"), "garbage").unwrap();
        fs::write(p.root.join("own/x.fdl.yml"), "schema: main").unwrap();
        for (target, link) in [
            ("../../models/mart", "again"),
            ("../../../models", "own/models"),
            ("../../sets/a", "../../models/back"),
            ("own", "alias"),
            ("../../one.fdl.yml", "one.fdl.yml"),
            ("..", "sets"),
            ("missing", "broken"),
        ] {
            std::os::unix::fs::symlink(target, p.root.join(link)).unwrap();
        }
        let files = description_files(&p.root).unwrap();
        let expected = ["again/t.fdl.yml", "one.fdl.yml", "own/x.fdl.yml"];
        assert_eq!(files, expected.map(PathBuf::from));
        // dbt reads the same file under `models`.
        fs::write(p.root.join("dbt_project.yml"), "").unwrap();
        assert!(errors(&p).contains(".dbtignore"));
        // Also when the link is inside the model path.
        let project = p.root.join("dbt_project.yml");
        fs::write(&project, "model-paths: [unused]").unwrap();
        read(&p, None).unwrap();
        fs::create_dir(p.root.join("real")).unwrap();
        fs::remove_file(p.root.join("again")).unwrap();
        fs::remove_file(p.root.join("models")).unwrap();
        fs::remove_file(p.root.join("own/models")).unwrap();
        std::os::unix::fs::symlink("../../../models", p.root.join("real/shared")).unwrap();
        fs::write(&project, "model-paths: [real]").unwrap();
        assert!(errors(&p).contains(".dbtignore"));
    }
    #[cfg(unix)]
    #[test]
    fn a_linked_guide_is_distributed_but_not_what_is_outside_beside_it() {
        let (tmp, p) = linked();
        let mart = tmp.path().join("models/mart");
        fs::write(mart.join("t.fdl.md"), "---\ntable: main.t\n---\nGuide").unwrap();
        fs::write(mart.join("t.fdl.ja.md"), "ガイド").unwrap();
        let paths = |checked: Checked| -> Vec<_> {
            { checked.documents.iter() }
                .map(|d| d.path.display().to_string())
                .collect()
        };
        assert_eq!(
            paths(read(&p, None).unwrap()),
            ["models/mart/t.fdl.ja.md", "models/mart/t.fdl.md"]
        );
        fs::write(mart.join("memo.txt"), "").unwrap();
        fs::write(mart.join("t.fdl.ja.md"), "[メモ](memo.txt)").unwrap();
        assert!(errors(&p).contains("memo.txt is hidden or outside"));
        fs::remove_file(mart.join("t.fdl.ja.md")).unwrap();
        for target in ["../../one.fdl.ja.md", ".t.fdl.ja.md", "memo.txt"] {
            fs::write(mart.join(target), "").unwrap();
            std::os::unix::fs::symlink(target, mart.join("t.fdl.ja.md")).unwrap();
            let e = errors(&p);
            assert!(e.contains("t.fdl.ja.md is hidden or outside"), "{e}");
            fs::remove_file(mart.join("t.fdl.ja.md")).unwrap();
        }
    }
    #[cfg(unix)]
    #[test]
    fn source_paths_start_at_the_top_of_the_repository() {
        let (tmp, p) = linked();
        std::os::unix::fs::symlink("../../models/mart", p.root.join("again")).unwrap();
        fs::write(tmp.path().join("models/mart/t.sql"), "").unwrap();
        fs::write(p.root.join("own/t.sql"), "").unwrap();
        let mut source = p.source().unwrap();
        source.insert("fdl:dbt".into(), json!({"manifest": "dbt.json"}));
        p.write_source(&source).unwrap();
        for (path, expected) in [
            ("own/t.sql", "sets/a/own/t.sql"),
            ("again/t.sql", "models/mart/t.sql"),
            ("models/gone.sql", "models/gone.sql"),
        ] {
            let manifest = json!({"nodes":{"model.a.t":{"resource_type":"model","schema":"main",
                "name":"t","original_file_path":path,"config":{"materialized":"table"}}}});
            fs::write(p.root.join("dbt.json"), manifest.to_string()).unwrap();
            let checked = read(&p, None).unwrap();
            assert_eq!(
                checked.table_descriptions["main.t"]["source_path"],
                expected
            );
        }
        // Outside a repository, the path stays as dbt gives it.
        fs::remove_dir_all(tmp.path().join(".git")).unwrap();
        let manifest = fs::read_to_string(p.root.join("dbt.json")).unwrap();
        let manifest = manifest.replace("models/gone.sql", "own/t.sql");
        fs::write(p.root.join("dbt.json"), manifest).unwrap();
        let checked = read(&p, None).unwrap();
        assert_eq!(
            checked.table_descriptions["main.t"]["source_path"],
            "own/t.sql"
        );
    }
    #[test]
    fn a_manifest_has_only_what_the_source_gives() {
        let (_tmp, p) = fixture();
        let manifest = read(&p, None).unwrap().manifest().unwrap();
        let source = p.source().unwrap();
        assert!(manifest.keys().eq(source.keys()), "{manifest:?}");
    }
    #[test]
    fn a_register_lists_the_identifiers_that_the_dataset_defines() {
        let (_tmp, p) = fixture();
        fs::write(
            p.root.join("t.fdl.yml"),
            "table: main.t\ncolumns: [{name: id, entity: a.item}]",
        )
        .unwrap();
        let write = |register: Value| {
            let mut source = p.source().unwrap();
            let entities = json!([{"name":"a.item","title":"Item","register":register}]);
            source.insert("entities".into(), entities);
            p.write_source(&source).unwrap();
        };
        write(json!({"table":"main.t","column":"id","label":"file"}));
        let entity = read(&p, None).unwrap().dataset["entities"][0].clone();
        assert_eq!(entity["title"], json!({"und":"Item"}));
        write(json!({"table":"main.t","column":"ID","label":"File"}));
        assert_eq!(read(&p, None).unwrap().dataset["entities"][0], entity);
        for (register, error) in [
            (
                json!({"table":"main.x","column":"id"}),
                "/table: unknown table main.x",
            ),
            (
                json!({"table":"main.t","column":"id","label":"x"}),
                "/label: unknown column main.t.x",
            ),
            (
                json!({"table":"main.t","column":"file"}),
                "/column: column main.t.file does not have the identifiers of a.item",
            ),
        ] {
            write(register);
            let e = errors(&p);
            assert!(e.contains(&format!("entities/0/register{error}")), "{e}");
        }
    }

    #[test]
    fn relations_name_two_identifiers_of_the_table() {
        let (_tmp, p) = fixture();
        let path = p.root.join("t.fdl.yml");
        let columns = "table: main.t\ncolumns: [{name: id, entity: a}, {name: file, entity: b}]\n";
        let write = |text: &str| fs::write(&path, text).unwrap();
        write(columns);
        let table = read(&p, None).unwrap().table_descriptions["main.t"].clone();
        assert!(table.get("relations").is_none());

        write(&format!(
            "{columns}relations: [{{subject: ID, property: owner, object: File}}]"
        ));
        assert_eq!(
            read(&p, None).unwrap().table_descriptions["main.t"]["relations"],
            json!([{"subject":"id","property":"owner","object":"file"}])
        );

        write(&format!(
            "{columns}relations: [{{subject: id, property: owner, object: oops}}, {{subject: id, property: owner, object: id}}, {{subject: id, property: owner, object: id}}]"
        ));
        let e = errors(&p);
        for s in [
            "t.fdl.yml/relations/0/object: unknown column main.t.oops",
            "t.fdl.yml/relations/1: subject and object are the same column",
            "t.fdl.yml/relations/2: duplicate relation (also /relations/1)",
        ] {
            assert!(e.contains(s), "{s}\n{e}");
        }

        write(
            "table: main.t\ncolumns: [{name: id, entity: a}]\nrelations: [{subject: id, property: owner, object: file}]",
        );
        assert!(errors(&p).contains("relations/0/object: column main.t.file has no entity"));
    }

    #[test]
    fn collects_unknown_subjects_columns_and_keys() {
        let (_tmp, p) = fixture();
        let path = p.root.join("t.fdl.yml");
        fs::write(&path,"table: main.t\nprimary_key: [ID]\ncolumns: [{name: ID, title: Code}, {name: file, asset: true}]").unwrap();
        let checked = read(&p, None).unwrap();
        assert_eq!(
            checked.dataset["resources"][0]["schema"]["primaryKey"][0],
            "id"
        );
        assert_eq!(
            checked.table_descriptions["main.t"]["columns"][0]["name"],
            "id"
        );
        fs::write(
            path,
            "table: main.t\nprimary_key: [oops]\ncolumns: [{name: bad}, {name: ID, asset: true}]",
        )
        .unwrap();
        for (name, text) in [
            ("both", "schema: main\ntable: main.t"),
            ("neither", "title: foo"),
            ("missing", "schema: other"),
            ("malformed", "table: ["),
        ] {
            fs::write(p.root.join(format!("{name}.fdl.yml")), text).unwrap();
        }
        let e = errors(&p);
        for s in [
            "unknown schema other",
            "bad",
            "oops",
            "asset column",
            "both.fdl",
            "neither.fdl",
            "malformed.fdl",
        ] {
            assert!(e.contains(s), "{e}");
        }
    }

    #[test]
    fn merges_disjoint_keys_and_reports_all_conflicting_sources() {
        let (_tmp, p) = fixture();
        let mut doc = p.source().unwrap();
        doc.get_mut("resources").unwrap()[0]["schema"]["fields"][0]["title"] = json!("Code");
        doc.insert("fdl:dbt".into(), json!({"manifest":"manifest.json"}));
        p.write_source(&doc).unwrap();
        let path = p.root.join("t.fdl.yml");
        fs::write(
            &path,
            "table: main.t\ncolumns: [{name: ID, description: Key}]",
        )
        .unwrap();
        assert!(errors(&p).contains("manifest.json"));
        let dbt = json!({"nodes":{"model.p.t":{"resource_type":"model","schema":"main","alias":"t","config":{"materialized":"table"},"columns":{"ID":{"name":"ID","config":{"meta":{"title":"Column"}}}}}}});
        fs::write(p.root.join("manifest.json"), dbt.to_string()).unwrap();
        fs::write(
            &path,
            "table: main.t\ncolumns: [{name: id, title: Identifier}]",
        )
        .unwrap();
        fs::write(
            p.root.join("z.fdl.yml"),
            "table: main.t\nsources: [missing]",
        )
        .unwrap();
        let e = errors(&p);
        for s in [
            "manifest.json#nodes.model.p.t",
            "datapackage.json/resources/0",
            "t.fdl.yml",
            "z.fdl.yml/sources/0",
        ] {
            assert!(e.contains(s), "{e}");
        }
        doc.remove("fdl:dbt");
        p.write_source(&doc).unwrap();
        fs::write(
            path,
            "table: main.t\ncolumns: [{name: ID, description: Key}]\nsources: [missing]",
        )
        .unwrap();
        fs::write(
            p.root.join("z.fdl.yml"),
            "table: main.t\nlicenses: [custom]",
        )
        .unwrap();
        doc.insert(
            "sources".into(),
            json!([{"id":"missing","title":"Resolved"}]),
        );
        p.write_source(&doc).unwrap();
        let checked = read(&p, None).unwrap();
        assert_eq!(
            checked.table_descriptions["main.t"]["sources"][0]["title"],
            "Resolved"
        );
        let c = &checked.table_descriptions["main.t"]["columns"][0];
        assert_eq!(c["title"]["und"], "Code");
        assert_eq!(c["description"]["und"], "Key");
    }

    #[test]
    fn checks_model_paths_and_guide_conflicts() {
        let (_tmp, p) = fixture();
        fs::create_dir(p.root.join("custom")).unwrap();
        fs::write(p.root.join("dbt_project.yml"), "model-paths: [custom]").unwrap();
        fs::write(
            p.root.join("custom/t.fdl.yml"),
            "table: main.t\ndocuments: [README.md]",
        )
        .unwrap();
        fs::write(p.root.join("README.md"), "Guide").unwrap();
        fs::write(
            p.root.join("body.fdl.md"),
            "---\ntable: main.t\n---\n[x](\n../out)",
        )
        .unwrap();
        let e = errors(&p);
        for s in [
            ".dbtignore",
            "duplicate guide",
            "body.fdl.md:4",
            "outside dataset",
        ] {
            assert!(e.contains(s), "{e}");
        }
        fs::write(p.root.join(".dbtignore"), "**/*.fdl.yml").unwrap();
        fs::write(p.root.join("custom/t.fdl.yml"), "table: main.t").unwrap();
        fs::write(
            p.root.join("body.fdl.md"),
            "---\ntable: main.t\n---\n[x](README.md)",
        )
        .unwrap();
        read(&p, None).unwrap();
    }
}
