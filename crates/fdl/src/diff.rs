//! What changed between two commit manifests. Decides the version number and
//! is what `fdl diff` prints.

use crate::manifest::{
    self, CIRCUMSTANCES, DEFINITIONS, DEPENDENCIES, DEPENDS_ON, DataFile, PROFILE, SOURCE_PATH,
    SQL, Snapshot, UNCHECKED, qualified,
};
use anyhow::Result;
use serde_json::{Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fmt;

/// How a change affects readers.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Level {
    /// Only the data changed.
    Patch,
    /// A table or column was added, or a description changed.
    Minor,
    /// A table or column was removed, or a type changed.
    Major,
}

#[derive(Debug, PartialEq)]
pub struct Change {
    pub level: Level,
    /// The table or column. Empty for the dataset.
    pub at: String,
    pub what: String,
}

impl fmt::Display for Change {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        let level = match self.level {
            Level::Patch => "patch",
            Level::Minor => "minor",
            Level::Major => "major",
        };
        let at = if self.at.is_empty() {
            "dataset"
        } else {
            &self.at
        };
        write!(f, "{level}  {at}: {}", self.what)
    }
}

/// Properties of a table that do not describe it.
pub const PHYSICAL_TABLE: [&str; 14] = [
    "type",
    "fdl:lastColumnId",
    "name",
    "schema",
    "path",
    "format",
    "mediatype",
    "materialized",
    SOURCE_PATH,
    PROFILE,
    UNCHECKED,
    DEPENDS_ON,
    SQL,
    DEPENDENCIES,
];
/// Properties of a column that do not describe it.
pub const PHYSICAL_FIELD: [&str; 8] = [
    "name",
    "type",
    "fdl:id",
    "fdl:type",
    "fdl:fields",
    "fdl:element",
    "fdl:key",
    "fdl:value",
];
const NESTED: [(&str, &str); 3] = [
    ("fdl:element", "element"),
    ("fdl:key", "key"),
    ("fdl:value", "value"),
];

/// Normalize only comparison copies. A foreign key is a set of *pairs*:
/// reordering either side alone changes which values have to match.
pub(crate) fn normalize_keys(schema: &mut Map<String, Value>) {
    if let Some(keys) = schema.get_mut("uniqueKeys").and_then(Value::as_array_mut) {
        for fields in keys.iter_mut().filter_map(Value::as_array_mut) {
            fields.sort_by(|a, b| a.as_str().cmp(&b.as_str()));
        }
        keys.sort_by_cached_key(Value::to_string);
    }
    if let Some(keys) = schema.get_mut("foreignKeys").and_then(Value::as_array_mut) {
        for key in keys.iter_mut() {
            let (Some(fields), Some(target)) = (
                key["fields"].as_array(),
                key["reference"]["fields"].as_array(),
            ) else {
                continue;
            };
            if fields.len() != target.len() {
                continue;
            }
            let mut pairs: Vec<_> = fields.iter().zip(target).collect();
            pairs.sort_by_key(|(field, _)| field.as_str());
            let (fields, target): (Vec<_>, Vec<_>) = pairs
                .into_iter()
                .map(|(a, b)| (a.clone(), b.clone()))
                .unzip();
            key["fields"] = Value::Array(fields);
            key["reference"]["fields"] = Value::Array(target);
        }
        keys.sort_by_cached_key(|key| {
            (
                key["fields"].to_string(),
                key["reference"]["resource"].to_string(),
                key["reference"]["fields"].to_string(),
            )
        });
    }
}

pub fn compare(before: &Snapshot, after: &Snapshot) -> Result<Vec<Change>> {
    compare_with(
        before,
        after,
        &|_, table| Data::read(before, table),
        &|_, table| Data::read(after, table),
    )
}

fn scan<'a>(snapshot: &'a Snapshot, table: &Map<String, Value>) -> Result<&'a [DataFile]> {
    manifest::scan(&snapshot.tables, table["name"].as_str().unwrap_or_default())
}

type Lookup<'a> = dyn Fn(&str, &Map<String, Value>) -> Result<Data> + 'a;

pub(crate) fn compare_with(
    before: &Map<String, Value>,
    after: &Map<String, Value>,
    old_data: &Lookup<'_>,
    new_data: &Lookup<'_>,
) -> Result<Vec<Change>> {
    let mut changes = Changes::default();
    let skip: Vec<_> = CIRCUMSTANCES
        .into_iter()
        .chain([
            "$schema",
            "resources",
            "fdl:schemas",
            DEPENDENCIES,
            DEFINITIONS,
        ])
        .collect();
    changes.descriptions("", before, after, &skip);
    let schemas = |manifest: &Map<String, Value>| named(manifest.get("fdl:schemas"));
    let (old, new) = (schemas(before), schemas(after));
    let names: BTreeSet<_> = old.iter().chain(&new).map(|(name, _)| name).collect();
    let nothing = Map::new();
    for name in names {
        let [a, b] = [&old, &new].map(|list| find(list, name).unwrap_or(&nothing));
        changes.descriptions(&format!("schema {name}"), a, b, &["name"]);
    }

    for (key, kind) in [
        (DEPENDENCIES, "dependency"),
        (DEFINITIONS, "definitions of"),
    ] {
        let get = |m: &Map<String, Value>| named(m.get(key));
        let (old, new) = (get(before), get(after));
        let names: BTreeSet<_> = old.iter().chain(&new).map(|(name, _)| name).collect();
        for name in names {
            let at = format!("{kind} {name}");
            let version = |u: &Map<String, Value>| {
                u.get("version").and_then(Value::as_str).map(str::to_owned)
            };
            match (find(&old, name), find(&new, name)) {
                (Some(a), Some(b)) if a.get("id") != b.get("id") => {
                    changes.add(Level::Minor, &at, "another dataset")
                }
                (Some(a), Some(b)) if a.get("entities") != b.get("entities") => {
                    changes.add(Level::Minor, &at, "entities changed")
                }
                (Some(a), Some(b)) if a.get("commit") != b.get("commit") => {
                    let [a, b] = [a, b].map(|u| version(u).unwrap_or_default());
                    changes.add(Level::Patch, &at, format!("version {a} to {b}"));
                }
                (Some(_), Some(_)) => {}
                (None, _) => changes.add(Level::Minor, &at, "added"),
                _ => changes.add(Level::Minor, &at, "removed"),
            }
        }
    }

    let documents = |manifest: &Map<String, Value>| -> Result<Named> {
        let documents = manifest::documents(manifest)?.into_iter();
        // Assets change with the column that names them.
        let documents = documents.filter(|d| !crate::manifest::is_asset(d));
        let name = |d: &Map<String, Value>| d["name"].as_str().unwrap_or_default().to_owned();
        Ok(documents.map(|d| (name(&d), d)).collect())
    };
    let (old, new) = (documents(before)?, documents(after)?);
    let names: BTreeSet<_> = old.iter().chain(&new).map(|(name, _)| name).collect();
    for name in names {
        let what = match (find(&old, name), find(&new, name)) {
            (Some(a), Some(b)) if a == b => continue,
            (Some(_), Some(_)) => "changed",
            (None, _) => "added",
            _ => "removed",
        };
        changes.add(Level::Minor, &format!("document {name}"), what);
    }

    let (old, new) = (tables(before)?, tables(after)?);
    for (name, a) in &old {
        let Some(b) = find(&new, name) else {
            changes.add(Level::Major, name, "table removed");
            continue;
        };
        changes.fields(name, &a["schema"]["fields"], &b["schema"]["fields"]);
        changes.keys(name, &a["schema"], &b["schema"]);
        changes.descriptions(name, a, b, &PHYSICAL_TABLE);
        if a.get(DEPENDENCIES) != b.get(DEPENDENCIES) {
            changes.add(Level::Minor, name, "upstream tables changed");
        }
        if a.get(DEPENDS_ON) != b.get(DEPENDS_ON) {
            changes.add(Level::Minor, name, "tables it is built from changed");
        }
        let (a, b) = (old_data(name, a)?, new_data(name, b)?);
        // Older descriptors identify deletes by the source Parquet alone.
        // Compare vectors as an additional check only when both have one.
        if a.paths != b.paths
            || a.rows != b.rows
            || a.vectors
                .iter()
                .any(|(path, blob)| b.vectors.get(path).is_some_and(|other| other != blob))
        {
            let rows = if a.rows == b.rows {
                format!("data changed, still {} rows", b.rows)
            } else {
                format!("data changed, {} to {} rows", a.rows, b.rows)
            };
            changes.add(Level::Patch, name, rows);
        }
    }
    for (name, b) in &new {
        if find(&old, name).is_none() {
            let rows = new_data(name, b)?.rows;
            changes.add(Level::Minor, name, format!("table added, {rows} rows"));
        }
    }
    Ok(changes.0)
}

/// The level of all changes together.
pub fn level(changes: &[Change]) -> Level {
    changes
        .iter()
        .map(|c| c.level)
        .max()
        .unwrap_or(Level::Patch)
}

#[derive(Default)]
struct Changes(Vec<Change>);

impl Changes {
    fn add(&mut self, level: Level, at: &str, what: impl Into<String>) {
        self.0.push(Change {
            level,
            at: at.into(),
            what: what.into(),
        });
    }

    fn descriptions(
        &mut self,
        at: &str,
        before: &Map<String, Value>,
        after: &Map<String, Value>,
        skip: &[&str],
    ) {
        let keys: BTreeSet<_> = before.keys().chain(after.keys()).collect();
        for key in keys {
            if !skip.contains(&key.as_str()) && before.get(key) != after.get(key) {
                self.add(Level::Minor, at, format!("{key} changed"));
            }
        }
    }

    fn keys(&mut self, at: &str, before: &Value, after: &Value) {
        if before.get("primaryKey") != after.get("primaryKey") {
            self.add(Level::Minor, at, "primaryKey changed");
        }
        let [old, new] = [before, after].map(|schema| {
            let mut keys = Map::new();
            for kind in ["uniqueKeys", "foreignKeys"] {
                if let Some(list) = schema.get(kind) {
                    keys.insert(kind.into(), list.clone());
                }
            }
            normalize_keys(&mut keys);
            Value::Object(keys)
        });
        for (kind, label) in [("uniqueKeys", "unique key"), ("foreignKeys", "foreign key")] {
            let [a, b] = [&old, &new].map(|v| v[kind].as_array().map_or(&[][..], Vec::as_slice));
            for (from, to, what) in [(a, b, "removed"), (b, a, "added")] {
                for key in from.iter().filter(|k| !to.contains(k)) {
                    self.add(Level::Minor, at, format!("{label} {what}: {key}"));
                }
            }
        }
    }

    /// Fields of a struct count as columns.
    fn fields(&mut self, at: &str, before: &Value, after: &Value) {
        let (before, after) = (named(Some(before)), named(Some(after)));
        for (name, a) in &before {
            let at = format!("{at}.{name}");
            match find(&after, name) {
                Some(b) => {
                    self.types(&at, a, b);
                    self.descriptions(&at, a, b, &PHYSICAL_FIELD);
                }
                None => self.add(Level::Major, &at, "column removed"),
            }
        }
        for (name, _) in &after {
            if find(&before, name).is_none() {
                self.add(Level::Minor, &format!("{at}.{name}"), "column added");
            }
        }
    }

    fn types(&mut self, at: &str, before: &Map<String, Value>, after: &Map<String, Value>) {
        let of = |node: &Map<String, Value>, key: &str| node.get(key).cloned().unwrap_or_default();
        let [a, b] = [before, after].map(|node| of(node, "fdl:type"));
        if a != b {
            let [a, b] = [a, b].map(|t| t.as_str().unwrap_or("unknown").to_owned());
            self.add(Level::Major, at, format!("type changed from {a} to {b}"));
            return;
        }
        for (key, name) in NESTED {
            if let [Value::Object(a), Value::Object(b)] = [before, after].map(|n| of(n, key)) {
                self.types(&format!("{at}.{name}"), &a, &b);
            }
        }
        self.fields(at, &of(before, "fdl:fields"), &of(after, "fdl:fields"));
    }
}

type Named = Vec<(String, Map<String, Value>)>;

fn named(list: Option<&Value>) -> Named {
    let items = list.and_then(Value::as_array).into_iter().flatten();
    items
        .filter_map(|item| Some((item["name"].as_str()?.to_owned(), item.as_object()?.clone())))
        .collect()
}

fn find<'a>(list: &'a Named, name: &str) -> Option<&'a Map<String, Value>> {
    list.iter().find(|(n, _)| n == name).map(|(_, v)| v)
}

fn tables(manifest: &Map<String, Value>) -> Result<Named> {
    let resources = manifest::tables(manifest)?.into_iter();
    Ok(resources
        .map(|r| (qualified(r["name"].as_str().unwrap_or_default()), r))
        .collect())
}

/// Changes that a broken build often makes: a table lost most of its rows, or a
/// column all of its values. They can be right, so a commit only warns of them.
pub fn losses(before: &Snapshot, after: &Snapshot) -> Result<Vec<String>> {
    let (old, new) = (tables(before)?, tables(after)?);
    let mut found = Vec::new();
    for (name, a) in &old {
        let Some(b) = find(&new, name) else {
            continue;
        };
        let (rows, left) = (Data::read(before, a)?.rows, Data::read(after, b)?.rows);
        if left < rows.div_ceil(2) {
            found.push(format!("table {name} went from {rows} to {left} rows"));
        }
        let (had, has) = (values(before, a)?, values(after, b)?);
        for (column, _) in had.iter().filter(|(_, some)| **some) {
            if left > 0 && has.get(column) == Some(&false) {
                found.push(format!(
                    "column {column} of table {name} no longer has any value"
                ));
            }
        }
    }
    Ok(found)
}

/// Whether each column has a value in some row, as far as the null counts tell.
fn values(snapshot: &Snapshot, resource: &Map<String, Value>) -> Result<BTreeMap<String, bool>> {
    let files = scan(snapshot, resource)?;
    let mut out = BTreeMap::new();
    for (name, field) in named(Some(&resource["schema"]["fields"])) {
        let Some(id) = field.get("fdl:id").map(Value::to_string) else {
            continue;
        };
        // None if the file does not count the nulls of the column, or if all of
        // its values may be in deleted rows.
        let some = |file: &DataFile| {
            let nulls = file.nulls.get(&id)?.as_u64()?;
            let values = file.rows?.saturating_sub(nulls);
            let deletes = file.deletes.as_ref().and_then(|d| d.rows);
            (values == 0 || values > deletes.unwrap_or(0)).then_some(values > 0)
        };
        let each: Vec<_> = files.iter().map(some).collect();
        if each.contains(&Some(true)) {
            out.insert(name, true);
        } else if !each.is_empty() && !each.contains(&None) {
            out.insert(name, false);
        }
    }
    Ok(out)
}

#[derive(Clone, Default)]
pub(crate) struct Data {
    pub paths: BTreeSet<String>,
    vectors: BTreeMap<String, std::sync::Arc<[u8]>>,
    pub rows: u64,
}

impl Data {
    fn read(snapshot: &Snapshot, resource: &Map<String, Value>) -> Result<Self> {
        let mut data = Self::default();
        for file in scan(snapshot, resource)? {
            data.rows += file.rows.unwrap_or_default();
            data.paths.insert(serde_json::to_string(&(
                &file.file.path,
                &file.file.hash,
                file.file.bytes().ok(),
                file.rows,
            ))?);
            if let Some(deletes) = &file.deletes {
                data.rows -= deletes.rows.unwrap_or_default().min(data.rows);
                data.paths.insert(serde_json::to_string(&(
                    &file.file.path,
                    &deletes.file.path,
                    &deletes.file.hash,
                    deletes.rows,
                ))?);
                if let Some(blob) = &file.vector {
                    data.vectors.insert(file.file.path.clone(), blob.clone());
                }
            }
        }
        Ok(data)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    /// Lines for the change from the first manifest to the second.
    fn lines(before: &Value, after: &Value) -> Vec<String> {
        let changes = compare_with(
            before.as_object().unwrap(),
            after.as_object().unwrap(),
            &|_, _| {
                Ok(Data {
                    rows: 5,
                    ..Default::default()
                })
            },
            &|_, _| {
                Ok(Data {
                    rows: 5,
                    ..Default::default()
                })
            },
        )
        .unwrap();
        changes.iter().map(ToString::to_string).collect()
    }

    fn package(fields: Value) -> Value {
        json!({"title": {"en": "Shop"}, "fdl:commit": "1", "resources": [{
            "name": "a",
            "schema": {"fields": fields},
            "type": "table",
        }]})
    }

    #[test]
    fn key_changes_preserve_the_mapping_of_columns() {
        let plain = package(json!([{"name":"x"}, {"name":"y"}]));
        let keyed = |a: &str, b: &str, c: &str, d: &str, target: &str| {
            let mut m = plain.clone();
            let schema = &mut m["resources"][0]["schema"];
            schema["uniqueKeys"] = json!([[a, b]]);
            schema["foreignKeys"] =
                json!([{"fields":[a,b],"reference":{"resource":target,"fields":[c,d]}}]);
            m
        };
        let one = keyed("x", "y", "a", "b", "main.parent");
        let added = lines(&plain, &one);
        assert_eq!(added.len(), 2);
        assert!(added[0].starts_with("minor  main.a: unique key added"));
        assert!(added[1].starts_with("minor  main.a: foreign key added"));
        assert!(lines(&one, &keyed("y", "x", "b", "a", "main.parent")).is_empty());
        for changed in [
            keyed("x", "y", "b", "a", "main.parent"),
            keyed("x", "y", "a", "b", "main.other"),
        ] {
            let changes = lines(&one, &changed);
            assert_eq!(changes.len(), 2);
            assert!(changes[0].starts_with("minor  main.a: foreign key removed"));
            assert!(changes[0].contains("main.parent"));
            assert!(changes[1].starts_with("minor  main.a: foreign key added"));
        }
        assert!(lines(&one, &plain)[0].starts_with("minor  main.a: unique key removed"));
    }

    #[test]
    fn tables_columns_and_types() {
        let one = package(json!([{"name": "x", "fdl:type": "int"}]));
        let two = package(json!([
            {"name": "x", "fdl:type": "int"}, {"name": "y", "fdl:type": "string"}
        ]));
        let long = package(json!([{"name": "x", "fdl:type": "long"}]));
        assert!(lines(&one, &one).is_empty());
        assert_eq!(lines(&one, &two), ["minor  main.a.y: column added"]);
        assert_eq!(lines(&two, &one), ["major  main.a.y: column removed"]);
        assert_eq!(
            lines(&one, &long),
            ["major  main.a.x: type changed from int to long"]
        );
        let mut renamed = one.clone();
        renamed["resources"][0]["name"] = json!("b");
        assert_eq!(
            lines(&one, &renamed),
            [
                "major  main.a: table removed",
                "minor  main.b: table added, 5 rows"
            ]
        );
        // `main` is the schema of a name without one.
        renamed["resources"][0]["name"] = json!("main.a");
        assert!(lines(&one, &renamed).is_empty());
    }

    #[test]
    fn lost_values() {
        let found = |before: Value, after: Value| {
            let [a, b] = [before, after].map(|files| {
                let one = package(json!([{"name": "x", "fdl:id": 1}, {"name": "no id"}]));
                Snapshot {
                    descriptor: one.as_object().unwrap().clone(),
                    tables: manifest::Tables::from([(
                        "a".into(),
                        serde_json::from_value(files).unwrap(),
                    )]),
                }
            });
            losses(&a, &b).unwrap()
        };
        let full = json!([{"path": "1", "rows": 10, "nulls": {"1": 5}}]);
        let empty = json!([{"path": "1", "rows": 10, "nulls": {"1": 10}}]);
        let lost = ["column x of table main.a no longer has any value"];
        assert_eq!(found(full.clone(), empty.clone()), lost);
        assert!(found(empty.clone(), empty.clone()).is_empty());
        // One file does not say how many nulls it has.
        let unknown =
            json!([{"path": "1", "rows": 10, "nulls": {"1": 10}}, {"path": "2", "rows": 1}]);
        assert!(found(full.clone(), unknown).is_empty());
        // The deleted rows may be the ones with values.
        let mut deleted = full.clone();
        deleted[0]["deletes"] = json!({"path": "d", "rows": 5});
        assert!(found(full, deleted.clone()).is_empty());
        assert!(found(deleted, empty).is_empty());
    }

    #[test]
    fn nested_types() {
        let of = |fields: Value| {
            let element = json!({"fdl:type": "struct", "fdl:fields": fields});
            package(json!([{"name": "l", "fdl:type": "list", "fdl:element": element}]))
        };
        let one = of(json!([{"name": "a", "fdl:type": "int"}]));
        let two = of(json!([
            {"name": "a", "fdl:type": "int"}, {"name": "b", "fdl:type": "string"}
        ]));
        let long = of(json!([{"name": "a", "fdl:type": "long"}]));
        assert_eq!(
            lines(&one, &two),
            ["minor  main.a.l.element.b: column added"]
        );
        assert_eq!(
            lines(&two, &one),
            ["major  main.a.l.element.b: column removed"]
        );
        assert_eq!(
            lines(&one, &long),
            ["major  main.a.l.element.a: type changed from int to long"]
        );
    }

    #[test]
    fn descriptions_and_data() {
        let before = package(json!([{"name": "x", "fdl:type": "int", "fdl:id": 1}]));
        let mut after = before.clone();
        // What belongs to the commit, and where columns and files are, is no change.
        after["fdl:commit"] = json!("2");
        after["fdl:message"] = json!("Update");
        after["resources"][0]["fdl:profile"] = json!({"path": "profiles/1.json"});
        after["resources"][0]["fdl:unchecked"] = json!(["primary_key"]);
        after["resources"][0]["fdl:lastColumnId"] = json!(2);
        after["resources"][0]["schema"]["fields"][0]["fdl:id"] = json!(2);
        assert!(lines(&before, &after).is_empty());
        after["resources"][0]["fdl:dependsOn"] = json!(["main.b"]);
        assert_eq!(
            lines(&before, &after),
            ["minor  main.a: tables it is built from changed"]
        );
        after["resources"][0]
            .as_object_mut()
            .unwrap()
            .remove("fdl:dependsOn");

        after["title"] = json!({"en": "Store"});
        after["fdl:schemas"] = json!([{"name": "main", "hidden": true}]);
        after["resources"][0]["description"] = json!({"en": "Sales"});
        after["resources"][0]["schema"]["fields"][0]["title"] = json!({"en": "X"});
        let snap = |m: &Value, files: Value| Snapshot {
            descriptor: m.as_object().unwrap().clone(),
            tables: manifest::Tables::from([("a".into(), serde_json::from_value(files).unwrap())]),
        };
        let a = snap(&before, json!([{"path":"tables/a/1.parquet","rows":5}]));
        let b = snap(
            &after,
            json!([{"path":"tables/a/2.parquet","rows":9,"deletes":{"path":"d","rows":2}}]),
        );
        assert_eq!(
            compare(&a, &b)
                .unwrap()
                .iter()
                .map(ToString::to_string)
                .collect::<Vec<_>>(),
            [
                "minor  dataset: title changed",
                "minor  schema main: hidden changed",
                "minor  main.a.x: title changed",
                "minor  main.a: description changed",
                "patch  main.a: data changed, 5 to 7 rows",
            ]
        );
    }
}
