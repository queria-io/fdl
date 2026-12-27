//! Quoting for DuckDB.

use crate::disk::slashed;
use std::path::Path;

pub fn sql_string(s: &str) -> String {
    format!("'{}'", s.replace('\'', "''"))
}

pub fn sql_ident(s: &str) -> String {
    format!("\"{}\"", s.replace('"', "\"\""))
}

/// A path of this computer as DuckDB takes it.
pub fn sql_path(path: &Path) -> String {
    sql_string(&slashed(path))
}
