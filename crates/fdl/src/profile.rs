//! Profiles: a summary of each table for readers that show or index it.
//!
//! A profile holds the row count, statistics of each column, the first rows
//! and, for a table with a geometry column, a sample of its shapes. It is made
//! from the data, which wins where the two differ, and readers work without it.

use crate::disk::slashed;
use crate::ducklake::Catalog;
use crate::manifest::PROFILE;
use crate::project::{Project, STATE_DIR};
use crate::sql::{sql_ident, sql_path, sql_string};
use crate::store::Store;
use anyhow::{Context, Result, bail, ensure};
use duckdb::Connection;
use reqsign_aws_v4::Credential;
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use std::fs;
use std::mem::ManuallyDrop;
use std::path::{Path, PathBuf};

const HEAD_ROWS: usize = 10;
/// Shapes sampled from the whole table.
const GEOMETRY_SAMPLE: usize = 500;
/// Vertex tolerance of the sampled shapes, in the column's units (about 11 m in degrees).
const SIMPLIFY_TOLERANCE: f64 = 0.0001;
const HISTOGRAM_BUCKETS: usize = 20;
/// A column with at most this many distinct values lists them all, so that a
/// column of codes or names can be searched by value.
const ALL_VALUES: usize = 2000;
/// Otherwise the most common ones are listed.
const TOP_VALUES: usize = 10;
/// Above this many rows, distinct values are estimated.
const EXACT_DISTINCT_ROWS: u64 = 1_000_000;
/// DuckDB holds a hash table for every distinct count of a query at once.
const COLUMNS_PER_QUERY: usize = 100;

/// Where systems keep their CA certificates. DuckDB looks in these places.
const CA_BUNDLES: [&str; 5] = [
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",
    "/etc/ssl/cert.pem",
];

type Object = Map<String, Value>;

/// Where a profile is kept on the author's machine until it is pushed.
pub fn local(project: &Project, path: &str) -> PathBuf {
    project.root.join(STATE_DIR).join(path)
}

/// Add `fdl:profile` to the tables that are not hidden. A table whose files
/// and columns equal the parent's keeps the parent's profile unread. A table
/// that cannot be read is committed without a profile.
pub async fn attach(
    project: &Project,
    resources: &mut [Value],
    parent: Option<&crate::manifest::Snapshot>,
    sources: &mut Sources<'_>,
) -> Result<()> {
    let previous = parent
        .and_then(|p| p.get("resources"))
        .and_then(Value::as_array)
        .map_or(&[][..], Vec::as_slice);
    for resource in resources.iter_mut() {
        let name = resource["name"].as_str().unwrap_or_default().to_owned();
        if crate::manifest::is_hidden(resource) || !crate::manifest::is_table(resource) {
            continue;
        }
        let kept = previous
            .iter()
            .find(|p| {
                p["name"] == resource["name"]
                    && data(p) == data(resource)
                    && parent.is_some_and(|prev| {
                        crate::manifest::unchanged(&prev.tables, &sources.tables, &name)
                    })
            })
            .and_then(|p| p.get(PROFILE));
        resource[PROFILE] = match kept {
            Some(profile) => profile.clone(),
            None => {
                match { sources.of(resource).await }.and_then(|source| source.profile(resource)) {
                    Ok(profile) => store(project, &profile)?,
                    Err(e) => {
                        eprintln!("warning: no profile for table {name}: {e:#}");
                        continue;
                    }
                }
            }
        };
    }
    Ok(())
}

/// Physical columns relevant to reuse of a checked scan.
pub fn data(resource: &Value) -> Vec<[&Value; 7]> {
    let fields = &resource["schema"]["fields"];
    let list = |v: &Value| v.as_array().map_or(0, Vec::len);
    (0..list(fields))
        .map(|i| {
            let f = &fields[i];
            [
                &f["name"],
                &f["type"],
                &f["fdl:type"],
                &f["fdl:element"],
                &f["fdl:fields"],
                &f["fdl:key"],
                &f["fdl:value"],
            ]
        })
        .collect()
}

/// Write a profile under the hash of its content and return the reference to it.
fn store(project: &Project, profile: &Value) -> Result<Value> {
    let bytes = serde_json::to_vec(profile)?;
    let hash = hex::encode(Sha256::digest(&bytes));
    let path = format!("profiles/{hash}.json");
    let file = local(project, &path);
    fs::create_dir_all(file.parent().unwrap())?;
    fs::write(&file, &bytes)?;
    Ok(json!({ "path": path, "bytes": bytes.len(), "hash": format!("sha256:{hash}") }))
}

#[derive(Clone, Copy, PartialEq)]
enum Kind {
    Numeric,
    Temporal,
    Boolean,
    Text,
    Geometry,
    Other,
}

struct Column {
    name: String,
    /// `fdl:type` of the field.
    iceberg_type: String,
    kind: Kind,
}

impl Column {
    fn new(field: &Value) -> Result<Self> {
        let text = |key: &str| field[key].as_str().map(str::to_owned);
        let iceberg_type = text("fdl:type").context("column without fdl:type")?;
        let kind = match iceberg_type.as_str() {
            "boolean" => Kind::Boolean,
            "int" | "long" | "float" | "double" => Kind::Numeric,
            t if t.starts_with("decimal(") => Kind::Numeric,
            "date" | "time" | "timestamp" | "timestamptz" => Kind::Temporal,
            // JSON text has the type "any".
            "string" if field["type"] == "string" => Kind::Text,
            "uuid" => Kind::Text,
            "geometry" => Kind::Geometry,
            _ => Kind::Other,
        };
        Ok(Self {
            name: text("name").context("column without name")?,
            iceberg_type,
            kind,
        })
    }
}

/// DuckDB takes the paths of folders with a slash at the end.
fn directory(path: &Path) -> String {
    format!("{}/", slashed(path).trim_end_matches('/'))
}

/// Where a commit reads its data. A build on a fetched catalog can write its
/// files straight to the store of the host.
pub struct Sources<'a> {
    pub tables: std::sync::Arc<crate::manifest::Tables>,
    project: &'a Project,
    ducklake: Option<&'a Catalog>,
    store: Option<&'a Store>,
    credential: Option<Credential>,
    // A debug build of DuckDB asserts on dropping a database that loaded DuckLake.
    here: ManuallyDrop<Option<Result<Source<'a>>>>,
    stored: ManuallyDrop<Option<Result<Source<'a>>>>,
}

impl<'a> Sources<'a> {
    pub fn new(
        project: &'a Project,
        ducklake: Option<&'a Catalog>,
        store: Option<&'a Store>,
    ) -> Self {
        Self {
            tables: Default::default(),
            project,
            ducklake,
            store,
            credential: None,
            here: ManuallyDrop::new(None),
            stored: ManuallyDrop::new(None),
        }
    }

    /// Take the current credentials for an S3 store. New ones need a new connection.
    async fn sign_in(&mut self) -> Result<()> {
        if let Some(Store::S3(_)) = self.store {
            let credential = crate::credentials::current().await?;
            let key = |c: &Credential| (c.access_key_id.clone(), c.session_token.clone());
            if self.credential.as_ref().map(key) != Some(key(&credential)) {
                std::mem::forget(self.stored.take());
                self.credential = Some(credential);
            }
        }
        Ok(())
    }

    pub fn set_tables(&mut self, tables: crate::manifest::Tables) {
        self.tables = std::sync::Arc::new(tables);
    }
    pub fn can_read(&self, resource: &Value) -> bool {
        is_here(&self.tables, self.project, resource)
            || self.ducklake.is_some() && self.store.is_some()
    }

    /// The two DuckLake attachments use different data roots. Never read a
    /// local table under the store's data path or vice versa.
    pub fn same_location(&self, left: &Value, right: &Value) -> bool {
        is_here(&self.tables, self.project, left) == is_here(&self.tables, self.project, right)
    }

    /// The files of the table have to be all here, or all in the store.
    pub async fn of(&mut self, resource: &Value) -> Result<&Source<'a>> {
        let (project, ducklake) = (self.project, self.ducklake);
        if self.store.is_some() && !is_here(&self.tables, project, resource) {
            self.sign_in().await?;
        }
        let credential = self.credential.as_ref();
        let source = match (ducklake, self.store) {
            (Some(ducklake), Some(store)) if !is_here(&self.tables, project, resource) => self
                .stored
                .get_or_insert_with(|| Source::open_stored(project, ducklake, store, credential)),
            _ => { &mut self.here }.get_or_insert_with(|| Source::open(project, ducklake)),
        };
        let source = source.as_mut().map_err(|e| anyhow::anyhow!("{e:#}"))?;
        source.tables = self.tables.clone();
        Ok(source)
    }
}

fn is_here(scans: &crate::manifest::Tables, project: &Project, resource: &Value) -> bool {
    let Some(files) = resource["name"].as_str().and_then(|n| scans.get(n)) else {
        return false;
    };
    files
        .iter()
        .flat_map(|f| std::iter::once(f).chain(f.deletes.as_deref()))
        .all(|f| project.root.join(&f.file.path).is_file())
}

pub struct Source<'a> {
    pub tables: std::sync::Arc<crate::manifest::Tables>,
    pub db: Connection,
    project: &'a Project,
    ducklake: bool,
    spatial: bool,
}

impl<'a> Source<'a> {
    fn open(project: &'a Project, catalog: Option<&Catalog>) -> Result<Self> {
        Self::attach(project, Connection::open_in_memory()?, catalog)
    }

    /// Read the data files from where a host stores them, also those that are
    /// not published yet.
    fn open_stored(
        project: &'a Project,
        catalog: &Catalog,
        store: &Store,
        credential: Option<&Credential>,
    ) -> Result<Self> {
        let (db, root) = match store {
            Store::Local(root) => (Connection::open_in_memory()?, root.clone()),
            Store::S3(op) => (
                connect_s3(&crate::store::duckdb_secret(
                    credential.context("no credentials for the store")?,
                )?)?,
                PathBuf::from(format!("s3://{}{}", op.info().name(), op.info().root())),
            ),
        };
        let catalog = Catalog {
            path: catalog.path.clone(),
            data: root.join(catalog.data.strip_prefix(&project.root)?),
        };
        Self::attach(project, db, Some(&catalog))
    }

    fn attach(project: &'a Project, db: Connection, catalog: Option<&Catalog>) -> Result<Self> {
        if let Some(catalog) = catalog {
            load(&db, "ducklake")?;
            db.execute_batch(&format!(
                "ATTACH {} AS lake (READ_ONLY, DATA_PATH {}, OVERRIDE_DATA_PATH true)",
                sql_string(&format!("ducklake:{}", slashed(&catalog.path))),
                sql_string(&directory(&catalog.data))
            ))?;
        }
        // They are loaded on first use, which is too late below.
        for extension in ["json", "parquet"] {
            load(&db, extension)?;
        }
        let spatial = load(&db, "spatial").is_ok();
        if let Some(catalog) = catalog {
            restrict(&db, &catalog.data)?;
        }
        Ok(Self {
            db,
            tables: Default::default(),
            project,
            ducklake: catalog.is_some(),
            spatial,
        })
    }

    /// What a query reads the table from.
    pub fn relation(&self, resource: &Value) -> Result<String> {
        let name = resource["name"].as_str().context("resource without name")?;
        // Tables that `fdl table add` imported are not in the catalog.
        if self.ducklake
            && let Some((schema, table)) = name.split_once('.')
            && self.in_catalog(schema, table)?
        {
            return Ok(format!("lake.{}.{}", sql_ident(schema), sql_ident(table)));
        }
        let files = crate::manifest::scan(&self.tables, name)?;
        ensure!(!files.is_empty(), "the table has no data files");
        let mut paths = Vec::new();
        for file in files {
            if file.deletes.is_some() {
                bail!("deleted rows can be read only through DuckLake");
            }
            let path = &file.file.path;
            let path = self.project.root.join(path);
            paths.push(sql_path(&path));
        }
        Ok(format!("read_parquet([{}])", paths.join(", ")))
    }

    fn in_catalog(&self, schema: &str, table: &str) -> Result<bool> {
        let sql = "SELECT count(*) > 0 FROM duckdb_tables() WHERE database_name = 'lake' AND schema_name = ? AND table_name = ?";
        Ok(self.db.query_row(sql, [schema, table], |r| r.get(0))?)
    }

    pub fn json(&self, sql: &str) -> Result<Value> {
        let text: Option<String> = self.db.query_row(sql, [], |r| r.get(0))?;
        Ok(match text {
            Some(text) => serde_json::from_str(&text)?,
            None => Value::Null,
        })
    }

    fn profile(&self, resource: &Value) -> Result<Value> {
        let relation = &self.relation(resource)?;
        let columns = resource["schema"]["fields"]
            .as_array()
            .context("no columns")?
            .iter()
            .map(Column::new)
            .collect::<Result<Vec<_>>>()?;
        let count = format!("SELECT count(*) FROM {relation}");
        let rows: i64 = self.db.query_row(&count, [], |r| r.get(0))?;
        let rows = rows as u64;

        let mut statistics = Vec::new();
        for part in columns.chunks(COLUMNS_PER_QUERY) {
            let expressions: Vec<_> = part.iter().map(|c| aggregate(c, rows)).collect();
            let found = self.json(&format!(
                "SELECT to_json([{}])::VARCHAR FROM {relation}",
                expressions.join(", ")
            ))?;
            for (i, column) in part.iter().enumerate() {
                statistics.push(self.column(relation, column, rows, &found[i])?);
            }
        }

        let shown: Vec<_> = columns
            .iter()
            .filter(|c| !matches!(c.kind, Kind::Geometry | Kind::Other))
            .map(|c| {
                let q = sql_ident(&c.name);
                let value = match c.iceberg_type.as_str() {
                    // JSON has no NaN or infinity.
                    "float" | "double" => format!("CASE WHEN isfinite({q}) THEN {q} END"),
                    _ => q,
                };
                format!("{}: {value}", sql_string(&c.name))
            })
            .collect();
        let mut head = Value::Null;
        if !shown.is_empty() {
            head = self.json(&format!(
                "SELECT to_json(list({{{}}}))::VARCHAR FROM (FROM {relation} LIMIT {HEAD_ROWS})",
                shown.join(", ")
            ))?;
        }
        if head.is_null() {
            head = json!([]);
        }
        let mut profile = json!({ "rows": rows, "columns": statistics, "head": head });
        if self.spatial
            && let Some(column) = columns.iter().find(|c| c.kind == Kind::Geometry)
        {
            match self.geometry(relation, &column.name) {
                Ok(geometry) => profile["geometry"] = geometry,
                Err(e) => eprintln!("warning: no shapes for {}: {e:#}", resource["name"]),
            }
        }
        Ok(profile)
    }

    fn column(&self, relation: &str, c: &Column, rows: u64, found: &Value) -> Result<Value> {
        let mut out = Object::new();
        out.insert("name".into(), json!(c.name));
        out.insert("type".into(), json!(c.iceberg_type));
        if c.kind == Kind::Geometry {
            return Ok(Value::Object(out));
        }
        let present = found["present"].as_u64().context("no statistics")?;
        out.insert("null_count".into(), json!(rows - present));
        let keys: &[&str] = match c.kind {
            Kind::Numeric => &["min", "max", "mean", "std"],
            Kind::Temporal if c.iceberg_type == "time" => &["min", "max"],
            Kind::Temporal => &["min", "max", "span_days"],
            Kind::Boolean => &["true_count", "false_count"],
            _ => &[],
        };
        for key in keys {
            out.insert((*key).into(), found[key].clone());
        }
        if c.kind == Kind::Numeric {
            for (i, key) in ["q1", "median", "q3"].into_iter().enumerate() {
                out.insert(key.into(), found["quartiles"][i].clone());
            }
        }
        if matches!(c.kind, Kind::Numeric | Kind::Temporal | Kind::Text) {
            let estimate = found["distinct"].as_u64().unwrap_or(0);
            self.values(relation, &c.name, estimate, &mut out)?;
        }
        if c.kind == Kind::Numeric {
            let histogram = self.histogram(relation, &c.name, &found["min"], &found["max"])?;
            out.insert("histogram".into(), histogram);
        }
        Ok(Value::Object(out))
    }

    /// Every value with its count when there are at most `ALL_VALUES`, else the
    /// most common. A whole list has as many entries as `distinct_count`.
    fn values(&self, relation: &str, name: &str, distinct: u64, out: &mut Object) -> Result<()> {
        let q = sql_ident(name);
        let mut query = self.db.prepare(&format!(
            "SELECT {q}::VARCHAR, count(*) FROM {relation} WHERE {q} IS NOT NULL
             GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {}",
            ALL_VALUES + 1
        ))?;
        let mut found: Vec<(String, i64)> = query
            .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?
            .collect::<Result<_, _>>()?;
        let distinct = if found.len() <= ALL_VALUES {
            found.len() as u64
        } else {
            found.truncate(TOP_VALUES);
            distinct.max(ALL_VALUES as u64 + 1)
        };
        let values: Vec<_> = found
            .into_iter()
            .map(|(value, count)| json!({ "value": value, "count": count }))
            .collect();
        out.insert("distinct_count".into(), json!(distinct));
        out.insert("values".into(), json!(values));
        Ok(())
    }

    fn histogram(&self, relation: &str, name: &str, min: &Value, max: &Value) -> Result<Value> {
        let (Some(min), Some(max)) = (min.as_f64(), max.as_f64()) else {
            return Ok(json!([]));
        };
        let width = if max > min {
            (max - min) / HISTOGRAM_BUCKETS as f64
        } else {
            1.0
        };
        // The range of extreme values does not fit a double.
        if !width.is_normal() {
            return Ok(json!([]));
        }
        let v = format!("{}::DOUBLE", sql_ident(name));
        let mut query = self.db.prepare(&format!(
            "SELECT greatest(least(floor(({v} - ?) / ?)::BIGINT, {}), 0), count(*)
             FROM {relation} WHERE isfinite({v}) GROUP BY 1 ORDER BY 1",
            HISTOGRAM_BUCKETS - 1
        ))?;
        let buckets: Vec<(i64, i64)> = query
            .query_map([min, width], |r| Ok((r.get(0)?, r.get(1)?)))?
            .collect::<Result<_, _>>()?;
        let edge = |bucket: i64| min + bucket as f64 * width;
        Ok(buckets
            .into_iter()
            .map(|(b, count)| json!({ "start": edge(b), "end": edge(b + 1), "count": count }))
            .collect())
    }

    /// The extent of a geometry column and a sample of its shapes.
    fn geometry(&self, relation: &str, name: &str) -> Result<Value> {
        let q = sql_ident(name);
        let mut out = self.json(&format!(
            "SELECT to_json({{
                 'column': {column}, 'count': count({q}),
                 'bbox': CASE WHEN min(ST_XMin({q})) IS NOT NULL THEN
                     [min(ST_XMin({q})), min(ST_YMin({q})), max(ST_XMax({q})), max(ST_YMax({q}))] END,
                 'types': coalesce(list_sort(list(DISTINCT ST_GeometryType({q})::VARCHAR)
                     FILTER ({q} IS NOT NULL)), [])
             }})::VARCHAR FROM {relation}",
            column = sql_string(name),
        ))?;
        let mut query = self.db.prepare(&format!(
            "SELECT ST_AsGeoJSON(ST_Simplify(g, {SIMPLIFY_TOLERANCE}))::VARCHAR FROM
             (SELECT {q} AS g FROM {relation} WHERE {q} IS NOT NULL)
             USING SAMPLE reservoir({GEOMETRY_SAMPLE} ROWS)"
        ))?;
        let shapes: Vec<Option<String>> = query
            .query_map([], |r| r.get(0))?
            .collect::<Result<_, _>>()?;
        let mut features = Vec::new();
        for shape in shapes.into_iter().flatten() {
            let shape: Value = serde_json::from_str(&shape)?;
            let parts = match shape["geometries"].as_array() {
                Some(parts) => parts.clone(),
                None => vec![shape],
            };
            for geometry in parts {
                features.push(json!({ "type": "Feature", "geometry": geometry, "properties": {} }));
            }
        }
        out["sample"] = json!({ "type": "FeatureCollection", "features": features });
        Ok(out)
    }
}

/// A connection that reads from the store of a host.
fn connect_s3(secret: &str) -> Result<Connection> {
    let db = Connection::open_in_memory()?;
    load(&db, "httpfs")?;
    // DuckDB reads the certificates at the first request, which comes after
    // `restrict` if the extensions are already installed.
    db.execute_batch(&format!(
        "SET allowed_paths = [{}]",
        CA_BUNDLES.map(sql_string).join(", ")
    ))?;
    // The error of DuckDB could repeat the credentials.
    if db.execute_batch(secret).is_err() {
        bail!("DuckDB does not take the credentials of the store");
    }
    Ok(db)
}

/// The catalog may be of others, and its views and paths must not reach other
/// files of this machine or of the store.
fn restrict(db: &Connection, data: &Path) -> Result<()> {
    db.execute_batch(&format!(
        "SET allowed_directories = [{}]; SET enable_external_access = false",
        sql_string(&directory(data))
    ))?;
    Ok(())
}

/// Load a DuckDB extension, installing it first if it is not there.
pub(crate) fn load(db: &Connection, extension: &str) -> Result<()> {
    if db.execute_batch(&format!("LOAD {extension}")).is_ok() {
        return Ok(());
    }
    let installed = db.execute_batch(&format!("INSTALL {extension}"));
    // On Windows, it fails if another process installs the extension at the same
    // time. The extension is there then.
    let loaded = db.execute_batch(&format!("LOAD {extension}"));
    loaded
        .map_err(|error| installed.err().unwrap_or(error))
        .with_context(|| format!("cannot load the DuckDB extension {extension}"))
}

/// A JSON object with the statistics of a column that one scan can compute.
fn aggregate(c: &Column, rows: u64) -> String {
    let q = sql_ident(&c.name);
    let distinct = if rows <= EXACT_DISTINCT_ROWS {
        format!("count(DISTINCT {q})")
    } else {
        format!("approx_count_distinct({q})")
    };
    let rest = match c.kind {
        Kind::Numeric => {
            // JSON has no NaN or infinity, and one of them would hide the rest.
            let v = format!("CASE WHEN isfinite({q}::DOUBLE) THEN {q}::DOUBLE END");
            format!(
                ", 'distinct': {distinct}, 'min': min({v}), 'max': max({v}),
                 'mean': avg({v}), 'std': stddev_samp({v}),
                 'quartiles': approx_quantile({v}, [0.25, 0.5, 0.75])"
            )
        }
        Kind::Temporal => {
            let span = if c.iceberg_type == "time" {
                "NULL".into()
            } else {
                format!("datediff('day', min({q})::TIMESTAMP, max({q})::TIMESTAMP)")
            };
            format!(
                ", 'distinct': {distinct}, 'min': min({q})::VARCHAR,
                 'max': max({q})::VARCHAR, 'span_days': {span}"
            )
        }
        Kind::Boolean => {
            format!(
                ", 'true_count': count(*) FILTER ({q}),
                 'false_count': count(*) FILTER (NOT {q})"
            )
        }
        Kind::Text => format!(", 'distinct': {distinct}"),
        Kind::Geometry | Kind::Other => String::new(),
    };
    format!("to_json({{'present': count({q}){rest}}})")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_restricted_connection_finds_the_certificates() -> Result<()> {
        // Installing the extension would read the certificates.
        load(&Connection::open_in_memory()?, "httpfs")?;
        let db = connect_s3(
            "CREATE SECRET (TYPE s3, KEY_ID 'k', SECRET 's', ENDPOINT '127.0.0.1:1', URL_STYLE 'path')",
        )?;
        db.execute_batch("SET http_retries = 0")?;
        restrict(&db, Path::new("s3://bucket/data"))?;
        let read = |path: &str| {
            db.execute_batch(&format!("FROM read_text('{path}')"))
                .unwrap_err()
                .to_string()
        };
        let error = read("s3://bucket/data/file");
        assert!(error.contains("Could not connect"), "{error}");
        for path in ["s3://bucket/other/file", "/etc/hosts"] {
            let error = read(path);
            assert!(error.contains("Permission Error"), "{error}");
        }
        Ok(())
    }
}
