//! `fdl log`, `fdl url`, `fdl diff --from`, and `fdl export --from`: reading published datasets.

use crate::diff::{self, Change};
use crate::host::{self, Host};
use crate::http_auth::{self, AuthKind, Scope};
use crate::manifest::{self, qualified};
use crate::project::{Project, SOURCE};
use crate::versions::{Listed, parse_list};
use anyhow::{Context, Result, bail};
use serde_json::{Map, Value};
use std::path::Path;

/// A published dataset: a host of this project, or a URL that anyone can read.
pub enum Dataset {
    Host(Host),
    Served(String),
}

impl Dataset {
    /// `from` is a URL and needs no dataset directory. `to` names a host.
    pub async fn open(dir: &Path, to: Option<&str>, from: Option<&str>) -> Result<Self> {
        Ok(match from {
            Some(url) => Self::Served(host::root(url)?),
            None => Self::Host(host::host(&Project::open(dir)?, to).await?),
        })
    }

    pub fn url(&self) -> &str {
        match self {
            Self::Host(host) => &host.url,
            Self::Served(url) => url,
        }
    }

    pub async fn find(&self, key: &str) -> Result<Option<Vec<u8>>> {
        match self {
            Self::Host(host) => Ok(host.store.read(key).await?.map(|object| object.bytes)),
            Self::Served(url) => http_auth::fetch(url, key, Scope::FromHost).await,
        }
    }

    async fn list(&self) -> Result<Value> {
        let list = self.find(SOURCE).await?;
        let list = list.with_context(|| format!("nothing is published at {}", self.url()))?;
        parse_list(&list)
    }

    /// Fetch and hash-verify the commit manifest of `version` (or `"latest"`).
    pub async fn manifest(&self, version: &str) -> Result<Map<String, Value>> {
        let list = self.list().await?;
        let versions = Listed::read(&list).context("no versions of FDL v2")?;
        let wanted = Listed::find(&versions, version)?;
        wanted.has_data()?;
        let bytes = self
            .find(&wanted.path)
            .await?
            .with_context(|| format!("missing {}", wanted.path))?;
        wanted.verified(&bytes)
    }

    /// Diff two published versions of this dataset.
    pub async fn diff(&self, before: &str, after: &str) -> Result<Vec<Change>> {
        let a = self.manifest(before).await?;
        let b = self.manifest(after).await?;
        let a = crate::local::load(self.url(), a, async |key| self.find(key).await).await?;
        let b = crate::local::load(self.url(), b, async |key| self.find(key).await).await?;
        diff::compare(&a, &b)
    }

    /// The versions, the newest first, with the message of each below it.
    pub async fn log(&self) -> Result<Vec<String>> {
        let list = self.list().await?;
        let mut versions = Listed::read(&list).context("no versions of FDL v2")?;
        versions.sort_by(|a, b| b.number.cmp(&a.number));
        let described = versions
            .iter()
            .flat_map(|version| describe(version, &list["resources"][version.position]));
        Ok(described.collect())
    }

    /// Where the tables of a version are read from, or the SQL that DuckDB
    /// reads them with. The latest version of a REST catalog is followed.
    pub async fn urls(&self, version: &str, sql: bool) -> Result<Vec<String>> {
        let list = self.list().await?;
        let versions = Listed::read(&list).context("no versions of FDL v2")?;
        let wanted = Listed::find(&versions, version)?;
        if let Some(reason) = &wanted.withdrawn {
            bail!("version {} was withdrawn: {reason}", wanted.number);
        }
        wanted.has_data()?;
        // It goes into SQL, and the list may not be ours.
        uuid::Uuid::parse_str(&wanted.commit).context("invalid commit ID")?;
        let catalog = list["resources"][wanted.position]["fdl:catalog"].as_str();
        let catalog = catalog.context("this dataset has no Iceberg catalog")?;
        let manifest = self.find(&wanted.path).await?;
        let manifest = manifest.with_context(|| format!("missing {}", wanted.path))?;
        let tables = manifest::tables(&wanted.verified(&manifest)?)?;
        let names = tables
            .iter()
            .filter_map(|table| table.get("name").and_then(Value::as_str))
            .map(qualified)
            .collect::<Vec<_>>();

        let url = self.url();
        let auth = match self {
            Self::Served(_) => http_auth::auth_kind(url, Scope::FromHost),
            Self::Host(_) => None,
        };
        let pinned = format!("rest/{}", wanted.commit);
        // An Iceberg client needs a server for the catalog, but not for files.
        let served = !url.starts_with("file://");
        if served && self.find(&format!("{pinned}/v1/config")).await?.is_some() {
            let endpoint = match version {
                "latest" => format!("{url}rest"),
                _ => format!("{url}{pinned}"),
            };
            let name = list["name"].as_str().unwrap_or("dataset");
            return Ok(vec![if sql {
                match &auth {
                    Some(auth) => {
                        format!("{}\n{}", secret(url, auth), attach(&endpoint, name, &names))
                    }
                    None => attach(&endpoint, name, &names),
                }
            } else {
                endpoint
            }]);
        }
        let files = names
            .iter()
            .map(|name| format!("{url}{catalog}{name}/metadata/v1.metadata.json"));
        Ok(files
            .map(|file| match sql {
                true => format!("SELECT * FROM iceberg_scan('{}');", quoted(&file, '\'')),
                false => file,
            })
            .collect())
    }
}

fn describe(version: &Listed, entry: &Value) -> Vec<String> {
    let mark = match (&version.withdrawn, &version.expired) {
        (Some(reason), _) => format!("  (withdrawn: {reason})"),
        (None, Some(_)) => "  (expired)".into(),
        (None, None) => String::new(),
    };
    let text = |value: &Value| value.as_str().unwrap_or_default().to_owned();
    let first = [
        version.number.to_string(),
        version.commit.clone(),
        text(&entry["fdl:published"]),
        text(&entry["fdl:author"]["name"]),
    ]
    .join("  ");
    let message = text(&entry["fdl:message"]);
    let message = message.lines().map(|line| format!("    {line}"));
    [format!("{}{mark}", first.trim_end())]
        .into_iter()
        .chain(message.map(|line| line.trim_end().to_owned()))
        .collect()
}

/// Before 2.0, DuckDB finds the tables of `main` only if it is the default
/// schema, and 2.0 refuses a default schema that does not exist.
pub fn attach(endpoint: &str, name: &str, tables: &[String]) -> String {
    let main = tables.iter().any(|table| table.starts_with("main."));
    let default_schema = if main { ", DEFAULT_SCHEMA 'main'" } else { "" };
    format!(
        "ATTACH 'x' AS \"{}\" (TYPE iceberg, ENDPOINT '{}', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none'{default_schema});",
        quoted(name, '"'),
        quoted(endpoint, '\''),
    )
}

/// The DuckDB secret for a host that needs credentials, with placeholders in
/// place of their values. It is an `http` secret because the `iceberg` type
/// covers only the catalog requests, not the metadata and data files.
fn secret(url: &str, auth: &AuthKind) -> String {
    let (note, credentials) = match auth {
        AuthKind::Bearer => ("", "BEARER_TOKEN '<FDL_TOKEN>'".to_owned()),
        AuthKind::Headers(names) => {
            let headers = names.iter().map(|name| {
                let name = quoted(name, '\'');
                format!("'{name}': '<{name}>'")
            });
            let headers = headers.collect::<Vec<_>>().join(", ");
            (
                "-- If this host redirects to another host, DuckDB sends these headers there too.\n",
                format!("EXTRA_HTTP_HEADERS MAP {{{headers}}}"),
            )
        }
    };
    format!(
        "{note}CREATE SECRET fdl_auth (TYPE http, {credentials}, SCOPE '{}');",
        quoted(url, '\'')
    )
}

fn quoted(text: &str, quote: char) -> String {
    text.replace(quote, &format!("{quote}{quote}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn attach_names_the_default_schema_only_if_it_exists() {
        let sql = attach("https://example.org/ds/rest", "a\"b", &["main.t".into()]);
        assert_eq!(
            sql,
            "ATTACH 'x' AS \"a\"\"b\" (TYPE iceberg, ENDPOINT 'https://example.org/ds/rest', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');"
        );
        assert!(!attach("https://example.org/", "ds", &["other.t".into()]).contains("SCHEMA"));
    }

    #[test]
    fn secret_covers_the_whole_host_with_placeholders() {
        assert_eq!(
            secret("https://example.org/ds/", &AuthKind::Bearer),
            "CREATE SECRET fdl_auth (TYPE http, BEARER_TOKEN '<FDL_TOKEN>', SCOPE 'https://example.org/ds/');"
        );
        let headers = AuthKind::Headers(vec!["X-Id".into(), "X-Key".into()]);
        assert_eq!(
            secret("https://example.org/ds/", &headers),
            "-- If this host redirects to another host, DuckDB sends these headers there too.\nCREATE SECRET fdl_auth (TYPE http, EXTRA_HTTP_HEADERS MAP {'X-Id': '<X-Id>', 'X-Key': '<X-Key>'}, SCOPE 'https://example.org/ds/');"
        );
    }
}
