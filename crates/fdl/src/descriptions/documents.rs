//! The documents of a dataset: guides, listed files and what they link to.
use super::Report;
use regex::Regex;
use serde_json::Value;
use std::collections::{BTreeMap, VecDeque};
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::process::Command;
use std::sync::LazyLock;

/// A file to distribute.
#[derive(Clone)]
pub struct Document {
    /// Relative to the dataset. Links between documents resolve against it.
    pub path: PathBuf,
    /// The schemas and tables that it was given for, and "" for the dataset.
    /// None if it is only linked from another document.
    pub about: Vec<String>,
    pub role: Option<&'static str>,
    /// What to distribute if not the file as it is.
    pub body: Option<String>,
}

#[derive(Default)]
struct Named {
    about: Vec<String>,
    role: Option<&'static str>,
}

#[derive(Default)]
pub(super) struct Documents {
    named: BTreeMap<PathBuf, Named>,
    pending: VecDeque<(PathBuf, String)>,
    guides: BTreeMap<String, String>,
    bodies: BTreeMap<PathBuf, String>,
}

fn relative(path: &Path) -> Option<PathBuf> {
    let mut result = PathBuf::new();
    for part in path.components() {
        match part {
            Component::Normal(s) if !s.to_string_lossy().starts_with('.') => result.push(s),
            Component::CurDir => (),
            Component::ParentDir if result.pop() => (),
            _ => return None,
        }
    }
    Some(result)
}

impl Documents {
    pub fn has_guide(&self, subject: &str) -> bool {
        self.guides.contains_key(subject)
    }

    fn name(
        &mut self,
        path: &Path,
        subject: &str,
        role: Option<&'static str>,
        origin: &str,
        report: &mut Report,
    ) {
        let Some(local) = relative(path) else {
            report.errors.push(format!(
                "{origin}: hidden path or outside dataset: {}",
                path.display()
            ));
            return;
        };
        let named = self.named.entry(local.clone()).or_default();
        if !named.about.iter().any(|s| s == subject) {
            named.about.push(subject.into());
        }
        named.role = named.role.or(role);
        self.pending.push_back((local, origin.into()));
    }

    pub fn guide(
        &mut self,
        subject: &str,
        path: &Path,
        body: Option<&str>,
        origin: &str,
        report: &mut Report,
    ) {
        if let Some(first) = self.guides.get(subject) {
            report.errors.push(format!(
                "{origin}: duplicate guide for {subject} (also {first})"
            ));
        } else {
            self.guides.insert(subject.into(), origin.into());
        }
        if let Some(text) = body {
            self.bodies.insert(path.to_owned(), text.to_owned());
        }
        self.name(path, subject, Some("guide"), origin, report);
    }

    pub fn list(&mut self, subject: &str, record: &Value, origin: &str, report: &mut Report) {
        if let Some(image) = record["image"].as_str() {
            let origin = format!("{origin}.image");
            self.name(Path::new(image), subject, Some("image"), &origin, report);
        }
        for (i, value) in record["documents"]
            .as_array()
            .into_iter()
            .flatten()
            .enumerate()
        {
            let Some(path) = value.as_str().map(Path::new) else {
                continue;
            };
            let label = format!("{origin}.documents[{i}]");
            if path.file_name().is_some_and(|s| s == "README.md") {
                self.guide(subject, path, None, &label, report);
            } else {
                self.name(path, subject, None, &label, report);
            }
        }
    }

    /// Follow the links and return every file to distribute.
    pub fn check(
        mut self,
        root: &Path,
        subjects: impl Iterator<Item = String>,
        report: &mut Report,
    ) -> Vec<Document> {
        static LINK: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(r#"\]\(\s*<([^>\n]+)|\]\(\s*([^)\s<>]+)|\bsrc\s*=\s*["']([^"']+)"#).unwrap()
        });
        static SCHEME: LazyLock<Regex> =
            LazyLock::new(|| Regex::new(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:").unwrap());
        let mut found: BTreeMap<PathBuf, Document> = BTreeMap::new();
        for subject in subjects {
            let candidate = Path::new(&subject.replace('.', "/")).join("README.md");
            if !self.named.contains_key(&candidate) && root.join(&candidate).is_file() {
                report.warnings.push(format!(
                    "{}: unlisted README; list it in documents",
                    candidate.display()
                ));
            }
        }
        while let Some((path, origin)) = self.pending.pop_front() {
            if found.contains_key(&path) {
                continue;
            }
            let file = root.join(&path);
            if let Ok(abs) = file.canonicalize()
                && abs.strip_prefix(root).ok().and_then(relative).is_none()
            {
                report.errors.push(format!(
                    "{origin}: {} is hidden or outside dataset",
                    path.display()
                ));
                continue;
            }
            if !file.is_file() {
                if self.named.contains_key(&path) {
                    report
                        .errors
                        .push(format!("{origin}: missing document {}", path.display()));
                } else if !file.is_dir() {
                    report
                        .warnings
                        .push(format!("{origin}: broken link to {}", path.display()));
                }
                continue;
            }
            let named = self.named.remove(&path).unwrap_or_default();
            let body = self.bodies.remove(&path);
            let document = Document {
                path: path.clone(),
                about: named.about,
                role: named.role,
                // The front matter was replaced by empty lines.
                body: body.as_deref().map(|b| b.trim_start().to_owned()),
            };
            found.insert(path.clone(), document);
            if !path
                .extension()
                .is_some_and(|s| s.eq_ignore_ascii_case("md"))
            {
                continue;
            }
            let text = match body.map(Ok).unwrap_or_else(|| fs::read_to_string(&file)) {
                Ok(text) => text,
                Err(e) => {
                    report.errors.push(format!("{}: {e}", path.display()));
                    continue;
                }
            };
            let mut offset = 0;
            let mut line = 1;
            for m in LINK.captures_iter(&text) {
                let start = m.get(0).unwrap().start();
                line += text[offset..start].matches('\n').count();
                offset = start;
                let target = m
                    .iter()
                    .skip(1)
                    .flatten()
                    .next()
                    .unwrap()
                    .as_str()
                    .split(['?', '#'])
                    .next()
                    .unwrap();
                if target.is_empty() || target.starts_with('/') || SCHEME.is_match(target) {
                    continue;
                }
                let at = format!("{}:{}", path.display(), line);
                match relative(&path.parent().unwrap_or(Path::new("")).join(target)) {
                    Some(next) => self.pending.push_back((next, at)),
                    None => report
                        .errors
                        .push(format!("{at}: hidden link or outside dataset: {target}")),
                }
            }
        }
        let paths: Vec<_> = found.keys().cloned().collect();
        for batch in paths.chunks(128) {
            let Ok(out) = Command::new("git")
                .current_dir(root)
                .args(["check-ignore", "-z", "--"])
                .args(batch)
                .output()
            else {
                break;
            };
            for file in out.stdout.split(|b| *b == 0).filter(|s| !s.is_empty()) {
                let file = String::from_utf8_lossy(file);
                let path = Path::new(file.as_ref());
                // What nobody listed may not be meant for others.
                if found.get(path).is_some_and(|d| d.about.is_empty()) {
                    found.remove(path);
                    report
                        .warnings
                        .push(format!("{file}: ignored by Git, so it is not distributed"));
                } else {
                    report.warnings.push(format!("{file}: ignored by Git"));
                }
            }
        }
        found.into_values().collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn links_and_placement() {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().canonicalize().unwrap();
        fs::create_dir(root.join("docs")).unwrap();
        fs::write(
            root.join("docs/g.md"),
            "[ok](../a.md) [folder](../docs) [missing](bad.png)",
        )
        .unwrap();
        fs::write(root.join("a.md"), "[cycle](docs/g.md)").unwrap();
        let mut report = Report::default();
        let mut docs = Documents::default();
        docs.list(
            "main.t",
            &json!({"documents":["docs/g.md"]}),
            "t",
            &mut report,
        );
        // One file can be about several things.
        docs.list("", &json!({"documents":["docs/g.md"]}), "d", &mut report);
        let found = docs.check(&root, std::iter::empty(), &mut report);
        assert!(report.errors.is_empty());
        assert_eq!(report.warnings.len(), 1);
        let found: Vec<_> = found
            .iter()
            .map(|d| (d.path.to_str().unwrap(), d.about.join(",")))
            .collect();
        assert_eq!(
            found,
            [("a.md", "".into()), ("docs/g.md", "main.t,".into())]
        );
        fs::write(root.join("a.md"), "![img](.env) <img src='../out'>").unwrap();
        let mut docs = Documents::default();
        docs.list("main.t",&json!({"documents":["a.md","docs/a.md","missing",".env","README.md","docs/README.md"],"image":"../a"}),"t",&mut report);
        fs::write(root.join("docs/a.md"), "").unwrap();
        docs.check(&root, std::iter::empty(), &mut report);
        for msg in [
            "hidden path",
            "duplicate guide",
            "missing document",
            "hidden link",
            "../out",
        ] {
            assert!(report.errors.iter().any(|e| e.contains(msg)), "{msg}");
        }
    }
}
