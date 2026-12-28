//! Collect and validate the same inputs for check, preview and commit.

use crate::keys::{
    FOREIGN, FOREIGN_KEYS, Table, UNIQUE, UNIQUE_KEYS, identity, problems, unidentified,
};
use crate::manifest::{SCHEMAS, qualified};
use crate::project::{Project, SOURCE};
use anyhow::{Context, Result, bail};
use dbt::Candidate;
pub use documents::Document;
use documents::Documents;
use serde_json::{Map, Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    path::{Path, PathBuf},
    process::Command,
};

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
    dataset: Value,
    schemas: Records,
    tables: Records,
    guides: BTreeSet<String>,
    pub documents: Vec<Document>,
    /// Data files that the source names and that are not here, as in a checkout
    /// from Git.
    pub missing: Vec<String>,
    /// Keys that dbt states and the dataset does not declare.
    candidates: Vec<Candidate>,
    /// Those that cannot be declared, and why.
    skipped: Vec<String>,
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
            let table = &self.tables[&name];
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
        self.preview_keys();
    }

    fn preview_keys(&self) {
        let line = |kind: &str, key: &Value| match kind {
            FOREIGN => {
                let reference = &key["reference"];
                let target = reference["resource"].as_str();
                let target = target.map_or(String::new(), |t| format!("resource: {t}, "));
                format!(
                    "{{ fields: {}, reference: {{ {target}fields: {} }} }}",
                    key["fields"], reference["fields"]
                )
            }
            _ => key.to_string(),
        };
        let print = |title: &str, keys: &[(&str, &str, &Value, String)]| {
            if !keys.is_empty() {
                println!("\n{title}");
            }
            let (mut table, mut kind) = ("", "");
            for (name, property, key, note) in keys {
                if table != *name {
                    println!("table: {name}");
                }
                if (table, kind) != (*name, *property) {
                    println!("{property}:");
                }
                (table, kind) = (name, property);
                println!("  - {}{note}", line(kind, key));
            }
        };
        let mut declared = vec![];
        for (name, table) in &self.tables {
            for kind in [UNIQUE, FOREIGN] {
                let keys = array(&table[kind]).iter();
                declared.extend(keys.map(|key| (name.as_str(), kind, key, String::new())));
            }
        }
        print("Declared keys", &declared);
        let candidates: Vec<_> = { self.candidates.iter() }
            .map(|c| {
                let note = c
                    .note
                    .as_ref()
                    .map(|n| format!("; {n}"))
                    .unwrap_or_default();
                (
                    c.table.as_str(),
                    c.kind,
                    &c.key,
                    format!("  # {}{note}", c.at),
                )
            })
            .collect();
        print(
            "Keys that dbt states. To declare one, copy it to the description of the table",
            &candidates,
        );
        if !self.skipped.is_empty() {
            println!("\nNot usable as keys");
        }
        for skipped in &self.skipped {
            println!("  {skipped}");
        }
    }

    /// Qualified names of the tables that listings show.
    fn visible(&self) -> BTreeSet<String> {
        let shown = |(name, table): &(&String, &Value)| {
            let schema = name.split_once('.').and_then(|(s, _)| self.schemas.get(s));
            !hidden(&self.dataset, schema, table, self.guides.contains(*name))
        };
        self.tables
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
            .filter(|name| array(&self.tables[*name]["licenses"]).is_empty())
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

    /// Readers of a listing cannot follow these keys.
    fn unseen(&self) -> Vec<String> {
        let visible = self.visible();
        let mut found = vec![];
        for name in &visible {
            for key in array(&self.tables[name]["foreign_keys"]) {
                if let Some(target) = key["reference"]["resource"].as_str()
                    && !visible.contains(target)
                {
                    found.push(format!(
                        "table {name}: a foreign key refers to the hidden table {target}"
                    ));
                }
            }
        }
        found
    }

    pub fn manifest(self) -> Result<Object> {
        let visible = self.visible();
        let mut dataset = self.dataset;
        let tables = self.tables;
        let root = dataset.as_object_mut().unwrap();
        // Documents are resources of the manifest, which say what they are about.
        for key in [
            "fdl:undescribed",
            "image",
            "documents",
            crate::manifest::UPSTREAMS,
            crate::manifest::DEFINITIONS,
        ] {
            root.remove(key);
        }
        let schemas: Vec<_> = self.schemas.into_iter().map(described_schema).collect();
        if !schemas.is_empty() {
            root.insert(SCHEMAS.into(), json!(schemas));
        }
        let resources = dataset["resources"]
            .as_array_mut()
            .context("missing resources")?;
        let written: BTreeMap<_, _> = { resources.iter() }
            .map(|r| (qualified(r["name"].as_str().unwrap()), r["name"].clone()))
            .collect();
        for r in resources.iter_mut() {
            let name = qualified(r["name"].as_str().unwrap());
            let mut description = tables[&name].as_object().unwrap().clone();
            description.remove("table");
            description.remove("documents");
            r.as_object_mut().unwrap().remove("columns");
            if let Some(columns) = description.remove("columns") {
                let fields = r["schema"]["fields"]
                    .as_array_mut()
                    .context("missing fields")?;
                for col in array(&columns) {
                    if let Some(field) = fields.iter_mut().find(|f| f["name"] == col["name"]) {
                        field
                            .as_object_mut()
                            .unwrap()
                            .extend(col.as_object().unwrap().clone());
                    }
                }
            }
            // Table Schema has names for these, so that other tools find them.
            if let Some(keys) = description.shift_remove("unique_keys") {
                r["schema"][UNIQUE_KEYS] = keys;
            }
            if let Some(mut keys) = description.shift_remove("foreign_keys") {
                for key in keys.as_array_mut().into_iter().flatten() {
                    if let Some(target) = key["reference"].get_mut("resource") {
                        *target = written[target.as_str().unwrap_or_default()].clone();
                    }
                }
                r["schema"][FOREIGN_KEYS] = keys;
            }
            let r = r.as_object_mut().unwrap();
            r.extend(description);
            // Settled here, so that readers need not know the rules.
            r.shift_remove("hidden");
            if !visible.contains(&name) {
                r.insert("hidden".into(), json!(true));
            }
        }
        Ok(dataset.as_object().unwrap().clone())
    }
}

fn described_schema((name, mut record): (String, Value)) -> Value {
    let record = record.as_object_mut().unwrap();
    record.remove("schema");
    record.remove("documents");
    let mut schema = json!({ "name": name });
    schema.as_object_mut().unwrap().append(record);
    schema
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
    candidates: Vec<Candidate>,
    proposed: Vec<Candidate>,
    skipped: Vec<String>,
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
            if let Some(keys) = value.get_mut("unique_keys").and_then(Value::as_array_mut) {
                keys.iter_mut().for_each(|key| self.spell(&name, key));
            }
            if let Some(keys) = value.get_mut("foreign_keys").and_then(Value::as_array_mut) {
                keys.iter_mut().for_each(|key| self.refer(&name, key));
            }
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
        let keys = [UNIQUE, FOREIGN].map(|kind| (kind, fields.remove(kind)));
        for (k, v) in fields.iter() {
            insert(record, k, v, k.clone(), format!("{origin}/{k}"));
        }
        for (kind, keys) in keys {
            // A wrong type was reported above.
            let Some(Value::Array(keys)) = keys else {
                continue;
            };
            let list = record.as_object_mut().unwrap().entry(kind);
            let list = list.or_insert_with(|| json!([])).as_array_mut().unwrap();
            for (i, key) in keys.into_iter().enumerate() {
                let at = format!("{origin}/{kind}/{i}");
                let same = (
                    name.clone(),
                    format!("{kind}/{}", identity(kind, &key, &name)),
                );
                if let Some(first) = self.origins.get(&same) {
                    let error = format!("{at}: duplicate {name}.{kind} (also {first})");
                    self.report.errors.push(error);
                    continue;
                }
                self.origins.insert(same, at.clone());
                let index = (name.clone(), format!("{kind}/{}", list.len()));
                self.origins.insert(index, at);
                list.push(key);
            }
        }
        self.origins
            .entry((name.clone(), kind.to_owned()))
            .or_insert_with(|| format!("{origin}/{kind}"));
    }

    /// Write the columns of a table as the data does.
    fn spell(&self, table: &str, columns: &mut Value) {
        for column in columns.as_array_mut().into_iter().flatten() {
            if let Some(name) = column.as_str()
                && let Some(actual) = self.spelling.get(&format!("{table}.{name}").to_lowercase())
            {
                *column = json!(actual);
            }
        }
    }

    fn refer(&self, table: &str, key: &mut Value) {
        if let Some(columns) = key.get_mut("fields") {
            self.spell(table, columns);
        }
        let Some(reference) = key.get_mut("reference").and_then(Value::as_object_mut) else {
            return;
        };
        let mut target = table.to_owned();
        if let Some(raw) = reference.get("resource").and_then(Value::as_str) {
            let actual = self.spelling.get(&raw.to_lowercase());
            target = actual.cloned().unwrap_or_else(|| raw.to_owned());
            if target == table {
                // Table Schema leaves out the name of the table itself.
                reference.shift_remove("resource");
            } else {
                reference.insert("resource".into(), json!(target));
            }
        }
        if let Some(columns) = reference.get_mut("fields") {
            self.spell(&target, columns);
        }
    }

    /// What the keys of each table have to agree with.
    fn keyed(&self, dataset: &Value) -> BTreeMap<String, Table> {
        let mut tables = BTreeMap::new();
        for resource in array(&dataset["resources"]) {
            if let Some(name) = resource["name"].as_str().map(qualified) {
                let record = &self.tables[&name];
                let (primary, unique) = (record.get("primary_key"), &record[UNIQUE]);
                let table = Table::new(&resource["schema"]["fields"], primary, unique);
                tables.insert(name, table);
            }
        }
        tables
    }

    fn check_foreign_keys(&mut self, tables: &BTreeMap<String, Table>) {
        let entity = |table: &str, column: &Value| {
            let mut columns = array(&self.tables[table]["columns"]).iter();
            let column = columns.find(|c| c["name"] == *column)?;
            column["entity"].as_str()
        };
        for (name, from) in tables {
            for (i, key) in array(&self.tables[name][FOREIGN]).iter().enumerate() {
                let at = &self.origins[&(name.clone(), format!("{FOREIGN}/{i}"))];
                let reference = &key["reference"];
                let target = reference["resource"].as_str().unwrap_or(name);
                let Some(to) = tables.get(target) else {
                    self.report.errors.push(format!(
                        "{at}/reference/resource: unknown table {target}: a foreign key refers to a table of the same dataset"
                    ));
                    continue;
                };
                let found = problems(key, (name, from), (target, to)).into_iter();
                let found = found.map(|(end, e)| format!("{at}{end}: {e}"));
                self.report.errors.extend(found);
                let pairs = array(&key["fields"])
                    .iter()
                    .zip(array(&reference["fields"]));
                for (i, (a, b)) in pairs.enumerate() {
                    if let (Some(a), Some(b)) = (entity(name, a), entity(target, b))
                        && a != b
                    {
                        self.report.warnings.push(format!(
                            "{at}/fields/{i}: the entity {a} refers to the entity {b}"
                        ));
                    }
                }
            }
        }
    }

    /// Split what dbt states about keys into candidates and what cannot be one.
    fn propose(&mut self, tables: &BTreeMap<String, Table>) {
        for mut candidate in std::mem::take(&mut self.candidates) {
            let kind = candidate.kind;
            let actual = self.spelling.get(&candidate.table.to_lowercase());
            let actual = actual.and_then(|name| Some((name.clone(), tables.get(name)?)));
            let Some((name, from)) = actual else {
                let reason = format!("{} is not in the dataset", candidate.table);
                self.skipped.push(format!("{}: {reason}", candidate.at));
                continue;
            };
            if kind == FOREIGN {
                self.refer(&name, &mut candidate.key);
            } else {
                self.spell(&name, &mut candidate.key);
            }
            candidate.table = name.clone();
            let key = &candidate.key;
            let declared = (
                name.clone(),
                format!("{kind}/{}", identity(kind, key, &name)),
            );
            if self.origins.contains_key(&declared) || kind == UNIQUE && from.identifies(key) {
                continue;
            }
            let mut reason = None;
            if kind == UNIQUE {
                if !from.has(key) {
                    reason = Some(format!("{key} are not columns of {name}"));
                }
            } else {
                let target = key["reference"]["resource"].as_str().unwrap_or(&name);
                let columns = &key["reference"]["fields"];
                let without_key = unidentified(columns, target);
                let found = tables
                    .get(target)
                    .map(|to| problems(key, (&name, from), (target, to)));
                let found = found.unwrap_or_else(|| {
                    vec![(String::new(), format!("{target} is not in the dataset"))]
                });
                for (_, problem) in found {
                    if problem == without_key {
                        candidate.note = Some(problem);
                    } else {
                        reason.get_or_insert(problem);
                    }
                }
            }
            match reason {
                Some(reason) => self.skipped.push(format!("{}: {reason}", candidate.at)),
                None => self.proposed.push(candidate),
            }
        }
        let order = |c: &Candidate| (c.table.clone(), c.kind == FOREIGN, c.key.to_string());
        self.proposed.sort_by_key(order);
        // dbt can state a key in a constraint and in a test.
        self.proposed.dedup_by(|a, b| order(a) == order(b));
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

    fn dbt(&mut self, root: &Path, config: &Value) {
        let Some(path) = config["manifest"].as_str() else {
            return;
        };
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
                let import = config["import_constraints"] == true;
                let stated = dbt::extract(&manifest, import, &mut errors);
                if import {
                    warnings.extend(stated.skipped_constraints());
                }
                self.candidates.extend(stated.candidates);
                self.skipped.extend(stated.skipped);
                for (where_, mut v) in stated.tables {
                    // dbt gives the path in its project. Readers look for it in the repository,
                    // whose pages do not follow a linked folder.
                    if let Some(source) = v["source_path"].as_str()
                        && let Some(top) = &repository
                        && let Ok(file) = root.join(source).canonicalize()
                        && let Some(file) = file.strip_prefix(top).ok().and_then(Path::to_str)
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
            }
            Err(e) => self
                .report
                .errors
                .push(format!("{SOURCE}/fdl:dbt/manifest: {path}: {e:#}")),
        }
    }
}

/// Extract only author-supplied descriptions, before a catalog can replace the
/// source fields with actual column names and types.
/// Table Schema also takes one column as a string, an empty string for the table
/// itself and resource names without a schema.
fn standard_foreign_key(key: &mut Value) {
    let list = |columns: &mut Value| {
        if columns.is_string() {
            *columns = json!([columns]);
        }
    };
    key.get_mut("fields").into_iter().for_each(list);
    let Some(reference) = key.get_mut("reference").and_then(Value::as_object_mut) else {
        return;
    };
    reference.get_mut("fields").into_iter().for_each(list);
    match reference.get("resource").and_then(Value::as_str) {
        Some("") => {
            reference.shift_remove("resource");
        }
        Some(name) => {
            let name = qualified(name);
            reference.insert("resource".into(), json!(name));
        }
        None => {}
    }
}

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
        for (standard, own) in [(UNIQUE_KEYS, UNIQUE), (FOREIGN_KEYS, FOREIGN)] {
            let Some(keys) = r["schema"].get(standard) else {
                continue;
            };
            if desc.get(own).is_some() {
                sources.report.errors.push(format!(
                    "{label}/{own}: duplicate of {label}/schema/{standard}"
                ));
            }
            desc[own] = keys.clone();
            if own == FOREIGN {
                { desc[own].as_array_mut().into_iter().flatten() }.for_each(standard_foreign_key);
            }
        }
        if desc.as_object().unwrap().len() > 1 {
            sources.insert(desc, &label, false, None);
        }
    }
}

impl Sources {
    fn check_targets(&mut self, root: &Path, dataset: &Value) {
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
            if r.get("fdl:files").is_none() {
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
            let primary = table
                .get("primary_key")
                .map(|key| identity(UNIQUE, key, &name));
            for (i, key) in array(&table[UNIQUE]).iter().enumerate() {
                let at = &self.origins[&(name.clone(), format!("{UNIQUE}/{i}"))];
                if primary.as_ref() == Some(&identity(UNIQUE, key, &name)) {
                    let warning = format!("{at}: the primary key of {name} says the same");
                    self.report.warnings.push(warning);
                }
                for (i, column) in array(key).iter().enumerate() {
                    if !fields.iter().any(|f| f["name"] == *column) {
                        self.report.errors.push(format!(
                            "{at}/{i}: unknown unique key column {column} on {name}"
                        ));
                    }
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
        let tables = self.keyed(dataset);
        self.check_foreign_keys(&tables);
        self.propose(&tables);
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
                && !array(&self.tables[name]["columns"])
                    .iter()
                    .any(|c| c["name"] == column["name"] && c["entity"] == entity["name"])
            {
                self.report.errors.push(format!(
                    "{at}/column: column {name}.{} does not have the entity {}",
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
    let mut report = Report::default();
    report.validate("manifest", manifest, SOURCE);
    report.finish()
}

/// With `published`, the tables are those of that manifest, not of the source.
pub fn read(project: &Project, published: Option<&Object>) -> Result<Checked> {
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
    let ducklake = obj.remove("fdl:ducklake");
    if let Some(published) = published {
        crate::parts::use_tables(obj, published)?;
    } else if let Some(config) = ducklake
        && let Err(e) = crate::ducklake::merge(&root, &config, obj)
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
    // From here on they are descriptions, which the manifest writes back.
    for r in dataset["resources"].as_array_mut().into_iter().flatten() {
        if let Some(schema) = r.get_mut("schema").and_then(Value::as_object_mut) {
            for key in [UNIQUE_KEYS, FOREIGN_KEYS] {
                schema.shift_remove(key);
            }
        }
    }
    sources.files(&root)?;
    if let Some(config) = dataset.as_object_mut().unwrap().remove("fdl:dbt") {
        sources.dbt(&root, &config);
    }
    // An empty DuckLake catalog is a failed build, not a dataset of definitions.
    // Without the README, the manifest would have no resources, which Data Packages need.
    let defines = !array(&dataset["entities"]).is_empty()
        && source.get("fdl:ducklake").is_none()
        && root.join("README.md").is_file();
    if array(&dataset["resources"]).is_empty() && !defines {
        sources.report.errors.push(format!(
            "{SOURCE}/resources: nothing to commit: add a table, or define `entities` and add README.md"
        ));
    }
    sources.check_targets(&root, &dataset);
    let Sources {
        mut schemas,
        mut tables,
        documents,
        origins,
        missing,
        proposed,
        skipped,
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
    let own: Vec<_> = array(&dataset["entities"])
        .iter()
        .filter_map(|e| e["name"].as_str())
        .collect();
    let elsewhere = { source.as_object() }
        .map(|source| crate::upstream::defined(project, source, published))
        .transpose()
        .unwrap_or_else(|e| {
            report.errors.push(format!("{e:#}"));
            None
        })
        .unwrap_or_default();
    let mut defined = own.clone();
    defined.extend(elsewhere.keys().map(String::as_str));
    let mut clashes = BTreeMap::new();
    for (kind, records) in [("schema", &mut schemas), ("table", &mut tables)] {
        for (name, v) in records.iter_mut() {
            rules::normalize(kind, v, &language);
            for note in rules::notes(v, &defined) {
                eprintln!("info: {name}{note}");
            }
            for entity in rules::foreign(v, &own) {
                if let Some(datasets) = elsewhere.get(entity).filter(|u| u.len() > 1) {
                    clashes.insert(entity.to_owned(), datasets);
                }
            }
        }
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
    let checked = Checked {
        dataset,
        schemas,
        tables,
        guides,
        documents,
        missing,
        candidates: proposed,
        skipped,
    };
    report.warnings.extend(checked.unlicensed());
    report.warnings.extend(checked.unseen());
    report.finish()?;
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
                dataset,
                schemas: Records::new(),
                tables: Records::from([("main.a".into(), a), ("main.b".into(), b)]),
                guides: BTreeSet::new(),
                documents: vec![],
                missing: vec![],
                candidates: vec![],
                skipped: vec![],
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
            "---\r\ntable: MAIN.t\r\n---\r\nGuide",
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
            assert_eq!(checked.tables["main.t"]["source_path"], expected);
        }
        // Outside a repository, the path stays as dbt gives it.
        fs::remove_dir_all(tmp.path().join(".git")).unwrap();
        let manifest = fs::read_to_string(p.root.join("dbt.json")).unwrap();
        let manifest = manifest.replace("models/gone.sql", "own/t.sql");
        fs::write(p.root.join("dbt.json"), manifest).unwrap();
        let checked = read(&p, None).unwrap();
        assert_eq!(checked.tables["main.t"]["source_path"], "own/t.sql");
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
        write(json!({"table":"Main.T","column":"ID","label":"File"}));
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
                "/column: column main.t.file does not have the entity a.item",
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
        let table = read(&p, None).unwrap().tables["main.t"].clone();
        assert!(table.get("relations").is_none());

        write(&format!(
            "{columns}relations: [{{subject: ID, property: owner, object: File}}]"
        ));
        assert_eq!(
            read(&p, None).unwrap().tables["main.t"]["relations"],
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
        assert_eq!(checked.tables["main.t"]["primary_key"][0], "id");
        assert_eq!(checked.tables["main.t"]["columns"][0]["name"], "id");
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
        assert_eq!(checked.tables["main.t"]["sources"][0]["title"], "Resolved");
        let c = &checked.tables["main.t"]["columns"][0];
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
