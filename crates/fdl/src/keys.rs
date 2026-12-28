//! Primary, unique and foreign keys: whether the data keeps what the author declared.

use crate::manifest::{UNCHECKED, qualified};
use crate::profile::{Source, Sources, data};
use crate::sql::sql_ident;
use anyhow::{Result, bail};
use serde_json::{Map, Value, json};
use std::collections::BTreeSet;

pub const PRIMARY: &str = "primary_key";
pub const UNIQUE: &str = "unique_keys";
pub const FOREIGN: &str = "foreign_keys";
/// Their names in the Table Schema of a commit manifest.
pub const UNIQUE_KEYS: &str = "uniqueKeys";
pub const FOREIGN_KEYS: &str = "foreignKeys";
/// Repeated or missing keys that an error shows.
const EXAMPLES: usize = 3;

/// A key that a table in a commit manifest declares.
#[derive(PartialEq)]
struct Key {
    kind: &'static str,
    columns: Vec<String>,
    /// The table and the columns that a foreign key refers to.
    target: Option<(String, Vec<String>)>,
}

impl Key {
    fn label(&self) -> String {
        let columns = self.columns.join(", ");
        match self.kind {
            UNIQUE => format!("unique key ({columns})"),
            FOREIGN => format!("foreign key ({columns})"),
            _ => "primary key".into(),
        }
    }
}

fn names(v: &Value) -> Vec<String> {
    let list = v.as_array().into_iter().flatten();
    list.filter_map(|c| Some(c.as_str()?.to_owned())).collect()
}

fn list(v: &Value) -> impl Iterator<Item = &Value> {
    v.as_array().into_iter().flatten()
}

fn name(resource: &Value) -> String {
    qualified(resource["name"].as_str().unwrap_or_default())
}

fn declared(resource: &Value) -> Vec<Key> {
    let key = |kind, columns: &Value, target| Key {
        kind,
        columns: names(columns),
        target,
    };
    let mut keys = vec![key(PRIMARY, &resource[PRIMARY], None)];
    let schema = &resource["schema"];
    keys.extend(list(&schema[UNIQUE_KEYS]).map(|columns| key(UNIQUE, columns, None)));
    keys.extend(list(&schema[FOREIGN_KEYS]).map(|foreign| {
        let reference = &foreign["reference"];
        let target = reference["resource"].as_str().map(qualified);
        let target = target.unwrap_or_else(|| name(resource));
        key(
            FOREIGN,
            &foreign["fields"],
            Some((target, names(&reference["fields"]))),
        )
    }));
    keys.retain(|key| !key.columns.is_empty());
    keys
}

/// Whether the resource says that keys of this kind were not checked.
fn unchecked(resource: &Value, kind: &str) -> bool {
    list(&resource[UNCHECKED]).any(|k| k == kind)
}

/// Refuse a table whose primary key repeats or is empty, whose unique key
/// repeats, or whose foreign key has values that the other table lacks. A key
/// that the parent declares for tables with the same files and columns was
/// checked before. A table that has keys that cannot be checked, such as one
/// whose files are only on the host, is marked.
pub async fn check(
    resources: &mut [Value],
    parent: Option<&Map<String, Value>>,
    sources: &mut Sources<'_>,
) -> Result<()> {
    let previous = parent
        .and_then(|p| p.get("resources"))
        .and_then(Value::as_array)
        .map_or(&[][..], Vec::as_slice);
    let find = |list: &[Value], table: &str| {
        { list.iter() }.position(|r| r.get("fdl:files").is_some() && name(r) == table)
    };
    let same = |r: &Value| find(previous, &name(r)).is_some_and(|p| data(&previous[p]) == data(r));
    let mut errors = Vec::new();
    let mut marks = vec![BTreeSet::new(); resources.len()];
    // A foreign key relies on the key that it refers to, so these come last.
    for foreign in [false, true] {
        for (i, resource) in resources.iter().enumerate() {
            if resource.get("fdl:files").is_none() {
                continue;
            }
            let table = name(resource);
            let before = find(previous, &table).map(|p| &previous[p]);
            for key in declared(resource) {
                if (key.kind == FOREIGN) != foreign {
                    continue;
                }
                let at = key.target.as_ref().and_then(|(t, _)| find(resources, t));
                if let (Some(at), Some((_, columns))) = (at, &key.target)
                    && !relied(&resources[at], columns).any(|kind| !marks[at].contains(kind))
                {
                    marks[i].insert(key.kind);
                    continue;
                }
                let target = at.map(|at| &resources[at]);
                if before.is_some_and(|p| !unchecked(p, key.kind) && declared(p).contains(&key))
                    && same(resource)
                    && target.is_none_or(same)
                {
                    continue;
                }
                let read: Vec<_> = [resource].into_iter().chain(target).collect();
                let found = { sources.of(&read).await }.and_then(|source| match target {
                    Some(target) => missing(source, resource, &key, target),
                    None => violations(source, resource, &key),
                });
                match found {
                    Ok(found) => errors.extend(found.into_iter().map(|e| {
                        format!("{}: {e}", resource["name"].as_str().unwrap_or_default())
                    })),
                    Err(e) if misread(&e) => {
                        let label = key.label();
                        return Err(e.context(format!("cannot check the {label} of table {table}")));
                    }
                    Err(e) => {
                        let label = key.label();
                        eprintln!("warning: {label} of table {table} not checked: {e:#}");
                        marks[i].insert(key.kind);
                    }
                }
            }
        }
    }
    for (resource, kinds) in resources.iter_mut().zip(marks) {
        if let Some(resource) = resource.as_object_mut() {
            set(resource, &kinds);
        }
    }
    if !errors.is_empty() {
        bail!(
            "the data does not keep the declared keys: correct the data or the declaration\n  {}",
            errors.join("\n  ")
        );
    }
    Ok(())
}

/// The kinds of the keys of a table that consist of these columns.
fn relied(target: &Value, columns: &[String]) -> impl Iterator<Item = &'static str> {
    let set: BTreeSet<_> = columns.iter().cloned().collect();
    let keys = declared(target).into_iter();
    keys.filter(move |key| {
        key.kind != FOREIGN && key.columns.iter().cloned().collect::<BTreeSet<_>>() == set
    })
    .map(|key| key.kind)
}

/// Whether the query does not fit the table, unlike a table that cannot be read.
fn misread(e: &anyhow::Error) -> bool {
    let e = format!("{e:#}");
    ["Binder Error", "Conversion Error", "Parser Error"]
        .iter()
        .any(|kind| e.contains(kind))
}

fn set(resource: &mut Map<String, Value>, kinds: &BTreeSet<&str>) {
    resource.shift_remove(UNCHECKED);
    if !kinds.is_empty() {
        // In the order in which they are declared.
        let kinds: Vec<_> = { [PRIMARY, UNIQUE, FOREIGN].into_iter() }
            .filter(|kind| kinds.contains(kind))
            .collect();
        resource.insert(UNCHECKED.into(), json!(kinds));
    }
}

/// Mark the keys that nothing has checked against the data of `old`.
pub fn mark(resource: &mut Map<String, Value>, old: &Value) {
    let before = declared(old);
    let keys = declared(&Value::Object(resource.clone()));
    let kinds = { keys.iter() }
        .filter(|key| unchecked(old, key.kind) || !before.contains(key))
        .map(|key| key.kind)
        .collect();
    set(resource, &kinds);
}

/// What the declaration of a foreign key has to agree with in a table.
#[derive(Default)]
pub struct Table {
    /// The name and the type of each column.
    columns: Vec<(Value, Type)>,
    keys: Vec<Value>,
}

#[derive(PartialEq, Clone)]
struct Type {
    name: String,
    /// Whether equal values are written alike, unlike those of a float.
    exact: bool,
}

impl Type {
    fn of(field: &Value) -> Self {
        let given = |key: &str| field[key].as_str().unwrap_or_default();
        let (package, own) = (given("type"), given("fdl:type"));
        let nested = ["fdl:fields", "fdl:element", "fdl:key"];
        let nested = nested.iter().any(|key| field.get(key).is_some());
        let name = match (package, own) {
            // Widths and scales do not matter to a comparison.
            ("integer", _) => "integer",
            (_, own) if own.starts_with("decimal") => "decimal",
            (package, "") => package,
            (_, own) => own,
        };
        let inexact = [
            "float",
            "double",
            "number",
            "geometry",
            "geography",
            "variant",
        ];
        Self {
            exact: !nested && !inexact.iter().any(|t| name.starts_with(t)),
            name: name.to_owned(),
        }
    }
}

impl Table {
    pub fn new(fields: &Value, primary: Option<&Value>, unique: &Value) -> Self {
        Self {
            columns: { list(fields).map(|f| (f["name"].clone(), Type::of(f))) }.collect(),
            keys: { primary.into_iter().chain(list(unique)).cloned() }.collect(),
        }
    }

    /// The table of a commit manifest.
    pub fn of(resource: &Map<String, Value>) -> Self {
        let none = Value::Null;
        let schema = resource.get("schema").unwrap_or(&none);
        Self::new(
            &schema["fields"],
            resource.get(PRIMARY),
            &schema[UNIQUE_KEYS],
        )
    }

    fn column(&self, name: &Value) -> Option<&Type> {
        self.columns.iter().find(|c| c.0 == *name).map(|c| &c.1)
    }

    pub fn has(&self, columns: &Value) -> bool {
        list(columns).all(|c| self.column(c).is_some())
    }

    /// Whether the columns are the primary key or a unique key, in any order.
    pub fn identifies(&self, columns: &Value) -> bool {
        let set = |v: &Value| names(v).into_iter().collect::<BTreeSet<_>>();
        self.keys.iter().any(|key| set(key) == set(columns))
    }
}

/// Why a foreign key cannot hold, whatever the data is: the place in its
/// declaration and the reason.
pub fn problems(
    foreign: &Value,
    (name, from): (&str, &Table),
    (target, to): (&str, &Table),
) -> Vec<(String, String)> {
    let (own, other) = (&foreign["fields"], &foreign["reference"]["fields"]);
    let mut found = Vec::new();
    for (at, columns, name, table) in [
        ("/fields", own, name, from),
        ("/reference/fields", other, target, to),
    ] {
        for (i, column) in list(columns).enumerate() {
            if table.column(column).is_none() {
                let column = column.as_str().unwrap_or_default();
                found.push((
                    format!("{at}/{i}"),
                    format!("unknown column {name}.{column}"),
                ));
            }
        }
    }
    let counts = [own, other].map(|v| list(v).count());
    if counts[0] != counts[1] {
        found.push((
            String::new(),
            format!("{} columns refer to {} columns", counts[0], counts[1]),
        ));
    }
    if !found.is_empty() {
        return found;
    }
    for (i, (a, b)) in list(own).zip(list(other)).enumerate() {
        let (Some(from), Some(to)) = (from.column(a), to.column(b)) else {
            continue;
        };
        let [a, b] = [a, b].map(|c| c.as_str().unwrap_or_default());
        let error = if from.name != to.name {
            format!(
                "{name}.{a} has the type {}, and {target}.{b} has {}",
                from.name, to.name
            )
        } else if !from.exact {
            format!(
                "{name}.{a} has the type {}, which a key cannot have",
                from.name
            )
        } else {
            continue;
        };
        found.push((format!("/fields/{i}"), error));
    }
    if !to.identifies(other) {
        found.push(("/reference/fields".into(), unidentified(other, target)));
    }
    found
}

pub fn unidentified(columns: &Value, target: &str) -> String {
    let columns = names(columns).join(", ");
    format!("({columns}) is neither the primary key nor a unique key of {target}")
}

/// The same for two declarations of one key, whatever the order of its columns.
/// The order of a foreign key says which columns belong together.
pub fn identity(kind: &str, key: &Value, table: &str) -> String {
    let mut own = names(if kind == FOREIGN { &key["fields"] } else { key });
    if kind != FOREIGN {
        own.sort();
        return json!(own).to_string();
    }
    let mut pairs: Vec<_> = { own.into_iter().zip(names(&key["reference"]["fields"])) }.collect();
    pairs.sort();
    let target = key["reference"]["resource"].as_str().unwrap_or(table);
    json!([pairs, target]).to_string()
}

/// How the changes of a commit name a unique or foreign key.
pub fn shown(kind: &str, key: &Value) -> String {
    if kind != FOREIGN_KEYS {
        return format!("unique key ({})", names(key).join(", "));
    }
    let reference = &key["reference"];
    let target = reference["resource"].as_str().unwrap_or("the table itself");
    format!(
        "foreign key ({}) to ({}) of {target}",
        names(&key["fields"]).join(", "),
        names(&reference["fields"]).join(", ")
    )
}

fn violations(source: &Source, resource: &Value, key: &Key) -> Result<Vec<String>> {
    let relation = source.relation(resource)?;
    let columns = &key.columns;
    let quoted: Vec<_> = columns.iter().map(|c| sql_ident(c)).collect();
    let shown = columns.join(", ");
    let mut found = Vec::new();

    let empty: Vec<_> = quoted.iter().map(|c| format!("{c} IS NULL")).collect();
    let empty = empty.join(" OR ");
    // As in SQL, a unique key does not cover rows without a value.
    if key.kind == PRIMARY {
        let count = format!("SELECT count(*) FROM {relation} WHERE {empty}");
        let rows: i64 = source.db.query_row(&count, [], |r| r.get(0))?;
        if rows > 0 {
            found.push(format!("({shown}) is empty in {rows} rows"));
        }
    }

    let list = quoted.join(", ");
    let repeated = source.json(&format!(
        "SELECT to_json({{
             'keys': count(*), 'rows': sum(n),
             'examples': list(key ORDER BY n DESC, key) FILTER (i <= {EXAMPLES})
         }})::VARCHAR FROM (
             SELECT n, key, row_number() OVER (ORDER BY n DESC, key) AS i FROM (
                 SELECT count(*) AS n, concat_ws(', ', {list}) AS key
                 FROM {relation} WHERE NOT ({empty}) GROUP BY {list} HAVING count(*) > 1))"
    ))?;
    if repeated["keys"].as_u64().unwrap_or(0) > 0 {
        found.push(format!(
            "{} values of ({shown}) repeat, in {} rows, such as {}",
            repeated["keys"],
            repeated["rows"],
            examples(&repeated)
        ));
    }
    Ok(found)
}

fn examples(found: &Value) -> String {
    let examples = list(&found["examples"]).filter_map(Value::as_str);
    let examples: Vec<_> = examples.map(|e| format!("({e})")).collect();
    examples.join(", ")
}

/// Values that the other table lacks. Rows without a value in one of the columns
/// refer to nothing, as in SQL.
fn missing(source: &Source, resource: &Value, key: &Key, target: &Value) -> Result<Vec<String>> {
    let (from, to) = (source.relation(resource)?, source.relation(target)?);
    let Some((name, others)) = &key.target else {
        return Ok(vec![]);
    };
    let columns: Vec<_> = key.columns.iter().map(|c| sql_ident(c)).collect();
    let each = |f: &dyn Fn(usize, &String) -> String, with: &str| {
        let parts: Vec<_> = columns.iter().enumerate().map(|(i, c)| f(i, c)).collect();
        parts.join(with)
    };
    let selected = each(&|i, c| format!("{c} AS k{i}"), ", ");
    let present = each(&|_, c| format!("{c} IS NOT NULL"), " AND ");
    let shown = each(&|i, _| format!("k{i}"), ", ");
    let same = each(
        &|i, _| format!("child.k{i} = parent.{}", sql_ident(&others[i])),
        " AND ",
    );
    let found = source.json(&format!(
        "SELECT to_json({{
             'keys': count(*), 'rows': sum(n),
             'examples': list(key ORDER BY n DESC, key) FILTER (i <= {EXAMPLES})
         }})::VARCHAR FROM (
             SELECT n, key, row_number() OVER (ORDER BY n DESC, key) AS i FROM (
                 SELECT n, concat_ws(', ', {shown}) AS key FROM (
                     SELECT {shown}, count(*) AS n FROM (
                         SELECT {selected} FROM {from} WHERE {present}) GROUP BY ALL) AS child
                 WHERE NOT EXISTS (SELECT 1 FROM {to} AS parent WHERE {same})))"
    ))?;
    if found["keys"].as_u64().unwrap_or(0) == 0 {
        return Ok(vec![]);
    }
    Ok(vec![format!(
        "{} values of ({}) are not in ({}) of {name}, in {} rows, such as {}",
        found["keys"],
        key.columns.join(", "),
        others.join(", "),
        found["rows"],
        examples(&found)
    )])
}
