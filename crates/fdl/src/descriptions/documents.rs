//! Check document placement and follow links without copying attachments.
use super::Report;
use regex::Regex;
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::process::Command;
use std::sync::LazyLock;

#[derive(Default)]
pub(super) struct Documents {
    named: BTreeMap<PathBuf, (PathBuf, String)>,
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

    fn name(&mut self, path: &Path, dest: &Path, origin: &str, report: &mut Report) {
        let Some(local) = relative(path) else {
            report.errors.push(format!(
                "{origin}: hidden path or outside dataset: {}",
                path.display()
            ));
            return;
        };
        if let Some((prev, first)) = self.named.get(&local) {
            if prev != dest {
                report.errors.push(format!(
                    "{origin}: {} already placed at {} by {first}",
                    local.display(),
                    prev.display()
                ));
            }
            return;
        }
        self.named
            .insert(local.clone(), (dest.to_owned(), origin.into()));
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
        self.name(
            path,
            &Path::new(&subject.replace('.', "/")).join("README.md"),
            origin,
            report,
        );
    }

    pub fn list(&mut self, subject: &str, record: &Value, origin: &str, report: &mut Report) {
        if let Some(image) = record["image"].as_str() {
            let path = Path::new(image);
            self.name(
                path,
                &relative(path).unwrap_or_default(),
                &format!("{origin}.image"),
                report,
            );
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
                let dest = Path::new(&subject.replace('.', "/"))
                    .join(path.file_name().unwrap_or_default());
                self.name(path, &dest, &label, report);
            }
        }
    }

    pub fn check(
        mut self,
        root: &Path,
        subjects: impl Iterator<Item = String>,
        report: &mut Report,
    ) {
        static LINK: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(r#"\]\(\s*<([^>\n]+)|\]\(\s*([^)\s<>]+)|\bsrc\s*=\s*["']([^"']+)"#).unwrap()
        });
        static SCHEME: LazyLock<Regex> =
            LazyLock::new(|| Regex::new(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:").unwrap());
        let mut seen = BTreeSet::new();
        let mut placed = BTreeMap::new();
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
            if !seen.insert(path.clone()) {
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
            let dest = self.named.get(&path).map_or(&path, |(dest, _)| dest);
            if let Some(old) = placed.insert(dest.clone(), path.clone()) {
                report.errors.push(format!(
                    "{origin}: {} and {} both map to {}",
                    old.display(),
                    path.display(),
                    dest.display()
                ));
            }
            if !path
                .extension()
                .is_some_and(|s| s.eq_ignore_ascii_case("md"))
            {
                continue;
            }
            let text = match self
                .bodies
                .remove(&path)
                .map(Ok)
                .unwrap_or_else(|| fs::read_to_string(&file))
            {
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
        for batch in placed.values().collect::<Vec<_>>().chunks(128) {
            if let Ok(out) = Command::new("git")
                .current_dir(root)
                .args(["check-ignore", "-z", "--"])
                .args(batch)
                .output()
            {
                for file in out.stdout.split(|b| *b == 0).filter(|s| !s.is_empty()) {
                    report
                        .warnings
                        .push(format!("{}: ignored by Git", String::from_utf8_lossy(file)));
                }
            }
        }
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
        docs.check(&root, std::iter::empty(), &mut report);
        assert!(report.errors.is_empty());
        assert_eq!(report.warnings.len(), 1);
        fs::write(root.join("a.md"), "![img](.env) <img src='../out'>").unwrap();
        let mut docs = Documents::default();
        docs.list("main.t",&json!({"documents":["a.md","docs/a.md","missing",".env","README.md","docs/README.md"],"image":"../a"}),"t",&mut report);
        fs::write(root.join("docs/a.md"), "").unwrap();
        docs.list("main.u", &json!({"documents":["a.md"]}), "u", &mut report);
        docs.check(&root, std::iter::empty(), &mut report);
        for msg in [
            "hidden path",
            "duplicate guide",
            "missing document",
            "both map",
            "already placed",
            "hidden link",
            "../out",
        ] {
            assert!(report.errors.iter().any(|e| e.contains(msg)), "{msg}");
        }
    }
}
