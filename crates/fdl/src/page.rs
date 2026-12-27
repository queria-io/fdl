//! `index.html` of a published folder: the latest version, for people who open
//! the site in a browser.
//!
//! It is one file without scripts, and loads nothing from other sites except
//! the images that guides name. Everything in it comes from the manifest,
//! which can hold what others wrote: text is escaped, HTML in guides is left
//! out, and links lead only to the web, to mail and to files of the version.

use crate::descriptions::qualified;
use crate::documents::{ABOUT, ROLE, TRANSLATION_OF};
use crate::package::{self, SOURCE};
use crate::profile::PROFILE;
use crate::publish::{Listed, version_list};
use crate::push::{Host, files};
use crate::store::Store;
use anyhow::{Context, Result};
use pulldown_cmark::{CowStr, Event, HeadingLevel, Options, Parser, Tag, TagEnd, html};
use serde_json::{Map, Value};
use std::collections::HashMap;
use std::fmt::Write;

type Object = Map<String, Value>;

const PAGE: &str = "index.html";
/// A page with this mark is ours to replace.
const MARK: &str = "<meta name=\"generator\" content=\"fdl\">";
/// More files than this are counted, not listed.
const MAX_FILES: usize = 10;

const STYLE: &str = "\
:root{color-scheme:light dark}\
body{font:16px/1.7 system-ui,sans-serif;max-width:60rem;margin:0 auto;padding:1.5rem 1rem 4rem;overflow-wrap:break-word}\
h1{line-height:1.3}h2{margin-top:3rem;border-bottom:1px solid #8886;padding-bottom:.3rem}\
.scroll{overflow-x:auto}table{border-collapse:collapse;font-size:.9rem}\
th,td{border-bottom:1px solid #8884;padding:.35rem .8rem .35rem 0;text-align:left;vertical-align:top}\
pre{white-space:pre-wrap;background:#8882;padding:.8rem;border-radius:.4rem}\
details{margin:1rem 0}code{font:.875em ui-monospace,monospace}img{max-width:100%}.meta{opacity:.75;font-size:.9rem}";

struct Labels {
    version: &'static str,
    published: &'static str,
    license: &'static str,
    all_versions: &'static str,
    read: &'static str,
    tables: &'static str,
    rows: &'static str,
    column: &'static str,
    kind: &'static str,
    description: &'static str,
    first_rows: &'static str,
    files: &'static str,
}

const ENGLISH: Labels = Labels {
    version: "Version",
    published: "Published",
    license: "License",
    all_versions: "All versions (JSON)",
    read: "Read with DuckDB",
    tables: "Tables",
    rows: "Rows",
    column: "Column",
    kind: "Type",
    description: "Description",
    first_rows: "First rows",
    files: "Parquet files",
};

const JAPANESE: Labels = Labels {
    version: "バージョン",
    published: "公開日時",
    license: "ライセンス",
    all_versions: "すべてのバージョン（JSON）",
    read: "DuckDB で読む",
    tables: "テーブル",
    rows: "行数",
    column: "列",
    kind: "型",
    description: "説明",
    first_rows: "先頭の行",
    files: "Parquet ファイル",
};

/// Write the page for the latest version. A bucket gets none, since it does
/// not serve `index.html` for a folder. A page that the author made stays.
pub async fn write(host: &Host) -> Result<()> {
    if !matches!(host.store, Store::Local(_)) {
        return Ok(());
    }
    let current = host.store.read(PAGE).await?;
    if let Some(page) = &current
        && !String::from_utf8_lossy(&page.bytes).contains(MARK)
    {
        return Ok(());
    }
    let list = host.store.read(SOURCE).await?.context("no version list")?;
    let list: Value = serde_json::from_slice(&list.bytes)?;
    let versions = version_list(host).await?;
    let latest = Listed::latest(&versions)?;
    let manifest = latest.manifest(host).await?;
    let mut read = HashMap::new();
    for path in shown(&manifest)? {
        if let Some(file) = host.store.read(&path).await? {
            read.insert(path, file.bytes);
        }
    }
    let page = Page {
        url: &host.url,
        number: latest.number.to_string(),
        published: list["resources"][latest.position]["fdl:published"]
            .as_str()
            .unwrap_or_default(),
        language: manifest
            .get("language")
            .and_then(Value::as_str)
            .unwrap_or("und"),
        documents: package::documents(&manifest)?,
        manifest: &manifest,
        read,
    };
    let html = page.html()?;
    host.store.replace(PAGE, html.into_bytes(), None).await?;
    Ok(())
}

fn is_guide(document: &Object) -> bool {
    document.get(ROLE).and_then(Value::as_str) == Some("guide")
        && !document.contains_key(TRANSLATION_OF)
}

/// The files whose content is on the page.
fn shown(manifest: &Object) -> Result<Vec<String>> {
    let guides = package::documents(manifest)?;
    let guides = guides.into_iter().filter(is_guide);
    let tables = package::tables(manifest)?;
    let profiles = tables
        .iter()
        .filter_map(|table| table.get(PROFILE)?.get("path"));
    let guides = guides.filter_map(|guide| guide.get("path").cloned());
    Ok(guides
        .chain(profiles.cloned())
        .filter_map(|path| path.as_str().map(str::to_owned))
        .collect())
}

struct Page<'a> {
    url: &'a str,
    number: String,
    published: &'a str,
    language: &'a str,
    manifest: &'a Object,
    documents: Vec<Object>,
    /// Content by path.
    read: HashMap<String, Vec<u8>>,
}

impl Page<'_> {
    fn html(&self) -> Result<String> {
        let labels = if self.language.split('-').next() == Some("ja") {
            &JAPANESE
        } else {
            &ENGLISH
        };
        let tables = package::tables(self.manifest)?;
        let visible = tables.iter().filter(|table| !table.contains_key("hidden"));
        let visible: Vec<_> = visible.collect();
        let name = string(self.manifest, "name").unwrap_or("dataset");
        let title = self.text(self.manifest, "title").unwrap_or(name);
        let about = self.text(self.manifest, "description");

        let mut out = format!(
            "<!doctype html>\n<html lang=\"{}\">\n<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width\">\n{MARK}\n<title>{}</title>\n",
            escape(self.language),
            escape(title)
        );
        if let Some(about) = about {
            writeln!(
                out,
                "<meta name=\"description\" content=\"{}\">",
                escape(about)
            )?;
        }
        write!(out, "<style>{STYLE}</style>\n<h1>{}</h1>\n", escape(title))?;
        if let Some(about) = about {
            writeln!(out, "<p>{}</p>", escape(about))?;
        }
        let mut facts = vec![
            format!("{} {}", labels.version, escape(&self.number)),
            format!("{} {}", labels.published, escape(self.published)),
        ];
        let licenses = self.licenses(self.manifest);
        if !licenses.is_empty() {
            facts.push(format!("{} {licenses}", labels.license));
        }
        facts.push(format!("<a href=\"{SOURCE}\">{}</a>", labels.all_versions));
        writeln!(out, "<p class=\"meta\">{}</p>", facts.join(" · "))?;
        out.push_str(&self.guides("", 0));

        // An Iceberg client needs a server for the catalog.
        if !self.url.starts_with("file://") {
            let names = tables.iter().filter_map(|table| string(table, "name"));
            let names: Vec<_> = names.map(qualified).collect();
            let attach = crate::read::attach(&format!("{}rest", self.url), name, &names);
            let mut sql = format!("INSTALL iceberg; LOAD iceberg;\n{attach}\n");
            if let Some(first) = visible.iter().find_map(|table| string(table, "name")) {
                let from = format!("\"{}\".{}", name.replace('"', "\"\""), qualified(first));
                write!(sql, "SELECT * FROM {from} LIMIT 10;")?;
            }
            write!(
                out,
                "<h2>{}</h2>\n<pre><code>{}</code></pre>\n",
                labels.read,
                escape(&sql)
            )?;
        }

        writeln!(out, "<h2>{}</h2>\n<ul>", labels.tables)?;
        for table in &visible {
            let name = qualified(string(table, "name").unwrap_or_default());
            let title = self.text(table, "title");
            let title = title.map(|title| format!(" {}", escape(title)));
            writeln!(
                out,
                "<li><a href=\"#{0}\"><code>{0}</code></a>{1}",
                escape(&name),
                title.unwrap_or_default()
            )?;
        }
        out.push_str("</ul>\n");
        for table in &visible {
            self.table(&mut out, table, labels)?;
        }
        out.push_str("</html>\n");
        Ok(out)
    }

    fn table(&self, out: &mut String, table: &Object, labels: &Labels) -> Result<()> {
        let name = qualified(string(table, "name").unwrap_or_default());
        let title = self.text(table, "title").unwrap_or(&name);
        write!(
            out,
            "<h2 id=\"{0}\">{1}</h2>\n<p class=\"meta\"><code>{0}</code>",
            escape(&name),
            escape(title)
        )?;
        let profile = table
            .get(PROFILE)
            .and_then(|profile| profile["path"].as_str());
        let profile = profile.and_then(|path| self.read.get(path));
        let profile: Value = match profile {
            Some(bytes) => serde_json::from_slice(bytes)?,
            None => Value::Null,
        };
        if let Some(rows) = profile["rows"].as_u64() {
            write!(out, " · {} {}", labels.rows, thousands(rows))?;
        }
        let licenses = self.licenses(table);
        if !licenses.is_empty() {
            write!(out, " · {} {licenses}", labels.license)?;
        }
        out.push_str("</p>\n");
        if let Some(about) = self.text(table, "description") {
            writeln!(out, "<p>{}</p>", escape(about))?;
        }
        out.push_str(&self.guides(&name, 2));

        write!(
            out,
            "<div class=\"scroll\"><table>\n<tr><th>{}<th>{}<th>{}\n",
            labels.column, labels.kind, labels.description
        )?;
        let fields = table
            .get("schema")
            .and_then(|schema| schema["fields"].as_array());
        let fields: Vec<_> = fields.into_iter().flatten().collect();
        for field in fields.iter().filter_map(|field| field.as_object()) {
            let texts = ["title", "description"].map(|key| self.text(field, key));
            let texts: Vec<_> = texts.into_iter().flatten().map(escape).collect();
            writeln!(
                out,
                "<tr><td><code>{}</code><td>{}<td>{}",
                escape(string(field, "name").unwrap_or_default()),
                escape(string(field, "type").unwrap_or_default()),
                texts.join("<br>")
            )?;
        }
        out.push_str("</table></div>\n");

        if let Some(rows) = profile["head"].as_array().filter(|rows| !rows.is_empty()) {
            write!(
                out,
                "<details><summary>{}</summary><div class=\"scroll\"><table>\n<tr>",
                labels.first_rows
            )?;
            let names = fields.iter().filter_map(|field| field["name"].as_str());
            let names: Vec<_> = names.collect();
            for name in &names {
                write!(out, "<th>{}", escape(name))?;
            }
            for row in rows {
                out.push_str("\n<tr>");
                for name in &names {
                    write!(out, "<td>{}", escape(&cell(&row[*name])))?;
                }
            }
            out.push_str("\n</table></div></details>\n");
        }

        let files = files(table)?;
        write!(out, "<p class=\"meta\">{}: ", labels.files)?;
        if files.len() > MAX_FILES {
            write!(out, "{}", files.len())?;
        } else {
            let links = files.iter().enumerate().filter_map(|(i, file)| {
                let path = string(file, "path")?;
                let size = file.get("bytes")?.as_u64()?;
                let path = escape(path);
                let size = thousands(size.div_ceil(1000));
                Some(format!("<a href=\"{path}\">{}</a> ({size} kB)", i + 1))
            });
            out.push_str(&links.collect::<Vec<_>>().join(", "));
        }
        out.push_str("</p>\n");
        Ok(())
    }

    /// A text in the dataset's language, or else in the first one there is.
    fn text<'v>(&self, described: &'v Object, key: &str) -> Option<&'v str> {
        let texts = described.get(key)?;
        let texts = match texts.as_object() {
            Some(texts) => texts.get(self.language).or_else(|| texts.values().next())?,
            None => texts,
        };
        texts.as_str()
    }

    fn licenses(&self, described: &Object) -> String {
        let licenses = described.get("licenses").and_then(Value::as_array);
        let shown = licenses.into_iter().flatten().filter_map(|license| {
            let id = license.as_str().or_else(|| license["id"].as_str())?;
            let url = license["url"].as_str().filter(|url| is_web(url));
            Some(match url {
                Some(url) => format!("<a href=\"{}\">{}</a>", escape(url), escape(id)),
                None => escape(id),
            })
        });
        shown.collect::<Vec<_>>().join(", ")
    }

    /// The guides to a table, or with "" to the dataset. Their headings go
    /// `deeper` levels down.
    fn guides(&self, about: &str, deeper: usize) -> String {
        let guides = self.documents.iter().filter(|document| {
            let subjects = document.get(ABOUT).and_then(Value::as_array);
            is_guide(document) && subjects.into_iter().flatten().any(|s| s == about)
        });
        let bodies = guides.filter_map(|guide| {
            let body = self.read.get(string(guide, "path")?)?;
            let body = String::from_utf8_lossy(body);
            Some(self.markdown(&body, string(guide, "name")?, deeper))
        });
        bodies.collect()
    }

    fn markdown(&self, body: &str, name: &str, deeper: usize) -> String {
        let options = Options::ENABLE_TABLES | Options::ENABLE_STRIKETHROUGH;
        let level = |level: HeadingLevel| {
            HeadingLevel::try_from((level as usize + deeper).min(6)).unwrap_or(level)
        };
        let mut events: Vec<_> = Parser::new_ext(body, options)
            .filter(|event| !matches!(event, Event::Html(_) | Event::InlineHtml(_)))
            .map(|event| match event {
                Event::Start(Tag::Link {
                    link_type,
                    dest_url,
                    title,
                    id,
                }) => Event::Start(Tag::Link {
                    link_type,
                    dest_url: self.target(&dest_url, name),
                    title,
                    id,
                }),
                Event::Start(Tag::Image {
                    link_type,
                    dest_url,
                    title,
                    id,
                }) => Event::Start(Tag::Image {
                    link_type,
                    dest_url: self.target(&dest_url, name),
                    title,
                    id,
                }),
                Event::Start(Tag::Heading {
                    level: from,
                    id,
                    classes,
                    attrs,
                }) => Event::Start(Tag::Heading {
                    level: level(from),
                    id,
                    classes,
                    attrs,
                }),
                Event::End(TagEnd::Heading(from)) => Event::End(TagEnd::Heading(level(from))),
                event => event,
            })
            .collect();
        // The page has a title already.
        let first = Event::End(TagEnd::Heading(HeadingLevel::H1));
        if deeper == 0
            && let Some(Event::Start(Tag::Heading {
                level: HeadingLevel::H1,
                ..
            })) = events.first()
            && let Some(end) = events.iter().position(|event| *event == first)
        {
            events.drain(..=end);
        }
        let mut out = String::new();
        html::push_html(&mut out, events.into_iter());
        out
    }

    /// Where a link in the document `name` leads: to the web, or to a file of
    /// the version. Anything else, such as `javascript:`, leads to this page.
    fn target<'t>(&self, link: &str, name: &str) -> CowStr<'t> {
        if is_web(link) || link.starts_with("mailto:") {
            return link.to_owned().into();
        }
        let link = link.split(['#', '?']).next().unwrap_or_default();
        let mut parts: Vec<_> = name.split('/').collect();
        parts.pop();
        for part in link.split('/') {
            match part {
                "" | "." => {}
                ".." => drop(parts.pop()),
                part => parts.push(part),
            }
        }
        let named = parts.join("/");
        let found = self.documents.iter();
        let found = found.filter(|d| string(d, "name") == Some(&named));
        let path = found.filter_map(|d| string(d, "path")).next();
        path.unwrap_or("#").to_owned().into()
    }
}

fn string<'v>(object: &'v Object, key: &str) -> Option<&'v str> {
    object.get(key)?.as_str()
}

fn is_web(url: &str) -> bool {
    url.starts_with("https://") || url.starts_with("http://")
}

fn cell(value: &Value) -> String {
    match value {
        Value::Null => String::new(),
        Value::String(text) => text.clone(),
        value => value.to_string(),
    }
}

fn thousands(number: u64) -> String {
    let digits = number.to_string();
    let groups = digits.as_bytes().rchunks(3).rev();
    let groups = groups.map(|group| String::from_utf8_lossy(group));
    groups.collect::<Vec<_>>().join(",")
}

fn escape(text: &str) -> String {
    text.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn what_authors_write_cannot_add_html() {
        let evil = "<script>alert(1)</script>";
        let manifest = json!({
            "name": "shop", "language": "ja",
            "title": {"en": "Shop", "ja": "店舗<b>"},
            "licenses": ["CC0-1.0", {"id": "x", "url": "javascript:alert(1)"}],
            "resources": [
                {"name": "sales", "title": {"en": evil},
                 "schema": {"fields": [{"name": "\"><i>", "type": "string", "description": {"en": evil}}]},
                 "fdl:files": [{"path": "tables/a.parquet", "bytes": 1200, "rows": 1}]},
                {"name": "secret", "hidden": true, "schema": {"fields": []}, "fdl:files": []},
                {"name": "docs/guide.md", "path": "assets/g", "fdl:role": "guide", "fdl:about": [""]},
                {"name": "photo.png", "path": "assets/p"},
            ],
        });
        let manifest = manifest.as_object().unwrap();
        let guide = format!(
            "# Shop\n{evil} <i>x</i>\n\n[bad](javascript:alert(1)) [web](https://example.org/) ![photo](../photo.png)\n\n## More"
        );
        let page = Page {
            url: "https://example.org/shop/",
            number: "1.0.0".into(),
            published: "2026-12-01T00:00:00Z",
            language: "ja",
            manifest,
            documents: package::documents(manifest).unwrap(),
            read: HashMap::from([("assets/g".to_owned(), guide.into_bytes())]),
        };
        let html = page.html().unwrap();
        for absent in ["<script", "<i>", "<b>", "javascript:", "secret"] {
            assert!(!html.contains(absent), "{absent}: {html}");
        }
        for present in [
            "<h1>店舗&lt;b&gt;</h1>",
            "<html lang=\"ja\">",
            "<a href=\"https://example.org/\">web</a>",
            "<img src=\"assets/p\" alt=\"photo\"",
            "<h2>More</h2>",
            "ENDPOINT 'https://example.org/shop/rest'",
            "<a href=\"tables/a.parquet\">1</a> (2 kB)",
            MARK,
        ] {
            assert!(html.contains(present), "{present}: {html}");
        }
        assert_eq!(html.matches("<h1").count(), 1);
    }

    #[test]
    fn numbers_are_grouped() {
        assert_eq!(
            [0, 999, 1000, 1234567].map(thousands),
            ["0", "999", "1,000", "1,234,567"]
        );
    }
}
