//! The documents of a dataset: guides, listed files and what they link to.
use super::Report;
use anyhow::{Context, Result, bail};
use regex::Regex;
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::fs;
use std::io::{Seek, Write};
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
    /// The documents that it links to.
    pub links: BTreeSet<PathBuf>,
    /// What to distribute if not the file as it is.
    pub body: Option<String>,
    /// The guide that it translates, and the language that it is in.
    pub translation: Option<(PathBuf, String)>,
}

/// The language of `file` if it is named as a translation of `guide`:
/// `README.ja.md` for `README.md`, `sales.fdl.ja.md` for `sales.fdl.md`.
fn translated(guide: &str, file: &str) -> Option<String> {
    let tag = file
        .strip_prefix(guide.strip_suffix("md")?)?
        .strip_suffix(".md")?;
    // Languages of three letters include `old`, `new` and `tmp`, which name copies
    // that are not meant for others.
    let primary = tag.split('-').next()?;
    let known = primary.len() == 2
        && language_tags::LanguageTag::parse(tag).is_ok_and(|parsed| parsed.validate().is_ok());
    known.then(|| tag.to_owned())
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
        // The files beside a guide that are named as its translations.
        let mut translations: BTreeMap<PathBuf, (PathBuf, String)> = BTreeMap::new();
        let guides = self.named.iter().filter(|(_, n)| n.role == Some("guide"));
        for guide in guides.map(|(path, _)| path.clone()).collect::<Vec<_>>() {
            let dir = guide.parent().unwrap_or(Path::new(""));
            let Some(name) = guide.file_name().and_then(|s| s.to_str()) else {
                continue;
            };
            let mut beside: Vec<_> = fs::read_dir(root.join(dir))
                .into_iter()
                .flatten()
                .flatten()
                .filter_map(|entry| entry.file_name().into_string().ok())
                .collect();
            beside.sort();
            for file in beside {
                if let Some(language) = translated(name, &file) {
                    let path = dir.join(&file);
                    let origin = format!("{}", path.display());
                    self.pending.push_back((path.clone(), origin));
                    translations.insert(path, (guide.clone(), language));
                }
            }
        }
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
            // Datasets can share a folder of guides through a link, unlike other files. A
            // translation has to be one of the real guide too, not a link to another file.
            let shared = self.bodies.contains_key(&path)
                || translations.get(&path).is_some_and(|(guide, _)| {
                    let real = |path: &Path| root.join(path).canonicalize().ok();
                    let name = |path: &Path| path.file_name()?.to_str().map(str::to_owned);
                    (self.bodies.contains_key(guide)
                        || found.get(guide).is_some_and(|d| d.body.is_some()))
                        && real(guide).zip(real(&path)).is_some_and(|(guide, file)| {
                            guide.parent() == file.parent()
                                && name(&guide).zip(name(&file)).is_some_and(|(guide, file)| {
                                    translated(&guide, &file).is_some()
                                })
                        })
                });
            if let Ok(abs) = file.canonicalize()
                && !shared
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
                links: BTreeSet::new(),
                // The front matter was replaced by empty lines.
                body: body.as_deref().map(|b| b.trim_start().to_owned()),
                translation: translations.remove(&path).filter(|_| named.role.is_none()),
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
            let fdl = path.to_string_lossy().contains(".fdl.");
            if fdl && found[&path].translation.is_some() && text.starts_with("---") {
                report.errors.push(format!(
                    "{}: a translation of a guide takes no front matter",
                    path.display()
                ));
            }
            let mut links = BTreeSet::new();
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
                    Some(next) => {
                        links.insert(next.clone());
                        self.pending.push_back((next, at));
                    }
                    None => report
                        .errors
                        .push(format!("{at}: hidden link or outside dataset: {target}")),
                }
            }
            if let Some(document) = found.get_mut(&path) {
                document.links = links;
            }
        }
        let ignored = ignored(root, found.keys()).unwrap_or_else(|e| {
            let e = format!("cannot tell which documents Git ignores: {e:#}");
            report.errors.push(e);
            Vec::new()
        });
        for path in ignored {
            let file = path.display();
            // What nobody listed may not be meant for others.
            if found[&path].about.is_empty() {
                report
                    .warnings
                    .push(format!("{file}: ignored by Git, so it is not distributed"));
                found.remove(&path);
            } else {
                report.warnings.push(format!("{file}: ignored by Git"));
            }
        }
        let present: BTreeSet<_> = found.keys().cloned().collect();
        for document in found.values_mut() {
            document.links.retain(|path| present.contains(path));
            // Readers find a translation by its guide, also if `documents` lists it.
            if document.translation.is_some() {
                document.about.clear();
            }
        }
        // What only a file that is left out links to is left out too.
        let listed =
            { found.iter() }.filter(|(_, d)| !d.about.is_empty() || d.translation.is_some());
        let mut pending: Vec<_> = listed.map(|(path, _)| path.clone()).collect();
        let mut reached = BTreeSet::new();
        while let Some(path) = pending.pop() {
            if reached.insert(path.clone()) {
                pending.extend(found[&path].links.iter().cloned());
            }
        }
        found.retain(|path, _| reached.contains(path));
        found.into_values().collect()
    }
}

/// Which of these files Git ignores. Fails if there is a repository that cannot
/// be asked, since the files would be public.
fn ignored<'a>(root: &Path, paths: impl Iterator<Item = &'a PathBuf>) -> Result<Vec<PathBuf>> {
    // Git takes no path beyond a symbolic link, and a link to an ignored file
    // is not ignored itself, so ask for the link and for what it leads to. It
    // takes no path in a submodule either, so ask each repository for what is
    // in it, and the repository around it for its directory.
    let mut asked: BTreeMap<PathBuf, BTreeMap<PathBuf, BTreeSet<&PathBuf>>> = BTreeMap::new();
    for path in paths {
        let file = root.join(path);
        let parent = file.parent().context("no directory")?.canonicalize()?;
        let name = file.file_name().context("no file name")?;
        for mut real in [parent.join(name), file.canonicalize()?] {
            while let Some(repository) = { real.ancestors().skip(1) }
                .find(|dir| {
                    let git = dir.join(".git");
                    git.is_file() || git.join("HEAD").exists()
                })
                .map(Path::to_owned)
            {
                let inside = real.strip_prefix(&repository)?.to_owned();
                let asked = asked.entry(repository.clone()).or_default();
                asked.entry(inside).or_default().insert(path);
                real = repository;
            }
        }
    }
    let mut found = BTreeSet::new();
    for (repository, asked) in asked {
        for path in check_ignore(&repository, asked.keys())? {
            found.extend(asked.get(&path).into_iter().flatten().copied().cloned());
        }
    }
    Ok(found.into_iter().collect())
}

fn check_ignore<'a>(
    repository: &Path,
    paths: impl Iterator<Item = &'a PathBuf>,
) -> Result<Vec<PathBuf>> {
    let mut input = tempfile::tempfile()?;
    for path in paths {
        input.write_all(path.to_str().context("path is not UTF-8")?.as_bytes())?;
        input.write_all(b"\0")?;
    }
    input.rewind()?;
    let out = Command::new("git")
        .current_dir(repository)
        .args(["check-ignore", "-z", "--stdin"])
        .stdin(input)
        .output()?;
    // 1 means that none is ignored.
    if !matches!(out.status.code(), Some(0 | 1)) {
        bail!("{}", String::from_utf8_lossy(&out.stderr).trim());
    }
    let names = std::str::from_utf8(&out.stdout)?.split_terminator('\0');
    Ok(names.map(PathBuf::from).collect())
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
            .map(|d| (d.path.as_path(), d.about.join(",")))
            .collect();
        assert_eq!(
            found,
            [("a.md", ""), ("docs/g.md", "main.t,")]
                .map(|(path, about)| (Path::new(path), about.into()))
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

    #[test]
    fn translations_beside_guides() {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().canonicalize().unwrap();
        fs::create_dir(root.join("docs")).unwrap();
        for (name, text) in [
            ("README.md", "Guide"),
            ("README.ja.md", "[図](docs/fig.png)"),
            ("README.zh-Hant.md", ""),
            ("README.draft.md", ""),
            ("README.x.md", ""),
            ("README.old.md", ""),
            ("docs/t.fdl.tmp.md", ""),
            ("docs/fig.png", ""),
            ("docs/t.fdl.md", ""),
            ("docs/t.fdl.ja.md", "本文"),
            ("docs/t.fdl.en.md", "---\ntable: main.t\n---"),
            ("docs/u.ja.md", ""),
        ] {
            fs::write(root.join(name), text).unwrap();
        }
        let mut report = Report::default();
        let mut docs = Documents::default();
        docs.guide("", Path::new("README.md"), None, "README.md", &mut report);
        let table = Path::new("docs/t.fdl.md");
        docs.guide("main.t", table, Some("Body"), "docs/t.fdl.md", &mut report);
        let record = json!({"documents":["README.zh-Hant.md"]});
        docs.list("main", &record, "d", &mut report);
        let found = docs.check(&root, std::iter::empty(), &mut report);
        let translated = found.iter().filter(|d| d.translation.is_some());
        assert!(translated.into_iter().all(|d| d.about.is_empty()));
        let found: Vec<_> = found
            .iter()
            .map(|d| {
                let of = d.translation.as_ref();
                let of = of.map(|(of, language)| (of.as_path(), language.as_str()));
                (d.path.as_path(), d.role, of)
            })
            .collect();
        assert_eq!(
            found,
            [
                ("README.ja.md", None, Some(("README.md", "ja"))),
                ("README.md", Some("guide"), None),
                ("README.zh-Hant.md", None, Some(("README.md", "zh-Hant"))),
                ("docs/fig.png", None, None),
                ("docs/t.fdl.en.md", None, Some(("docs/t.fdl.md", "en"))),
                ("docs/t.fdl.ja.md", None, Some(("docs/t.fdl.md", "ja"))),
                ("docs/t.fdl.md", Some("guide"), None),
            ]
            .map(|(path, role, of)| (
                Path::new(path),
                role,
                of.map(|(of, tag)| (Path::new(of), tag))
            ))
        );
        assert_eq!(report.errors.len(), 1, "{:?}", report.errors);
        assert!(report.errors[0].contains("t.fdl.en.md"));
    }

    // Windows lets only some accounts create symbolic links.
    #[cfg(unix)]
    #[test]
    fn unlisted_files_that_git_ignores_are_left_out() {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().canonicalize().unwrap();
        let git = |args: &[&str]| {
            let out = Command::new("git").current_dir(&root).args(args).output();
            assert!(out.unwrap().status.success());
        };
        git(&["init", "-q"]);
        for dir in ["real", "sub", "hidden"] {
            fs::create_dir(root.join(dir)).unwrap();
        }
        for (name, text) in [
            (
                ".gitignore",
                "secret.txt\nlisted.txt\nmemo.md\nhidden\na.ja.md\n",
            ),
            ("a.ja.md", "[1](ja.png)"),
            ("ja.png", ""),
            ("memo.md", "[draft](draft.png)"),
            ("draft.png", ""),
            ("sub/s.txt", ""),
            ("sub/secret.md", ""),
            ("sub/.gitignore", "secret.md"),
            ("hidden/h.txt", ""),
            ("secret.txt", ""),
            ("listed.txt", ""),
            ("real/x.txt", ""),
            ("real/secret.txt", ""),
            ("z.txt", ""),
            (
                "a.md",
                "[1](secret.txt) [2](alias.txt) [3](link/x.txt) [4](link/secret.txt) [5](z.txt) [6](memo.md) [7](sub/s.txt) [8](sub/secret.md) [9](hidden/h.txt)",
            ),
        ] {
            fs::write(root.join(name), text).unwrap();
        }
        std::os::unix::fs::symlink("secret.txt", root.join("alias.txt")).unwrap();
        std::os::unix::fs::symlink("real", root.join("link")).unwrap();
        // A submodule, and a repository that is not part of this one.
        for dir in ["sub", "hidden"] {
            let dir = root.join(dir);
            let git = |args: &[&str]| {
                let mut git = Command::new("git");
                git.current_dir(&dir)
                    .args(["-c", "user.name=t", "-c", "user.email=t@example.com"]);
                assert!(git.args(args).output().unwrap().status.success());
            };
            git(&["init", "-q"]);
            git(&["commit", "-q", "--allow-empty", "-m", "x"]);
        }
        git(&["add", "sub"]);
        let find = |report: &mut Report| {
            let mut docs = Documents::default();
            let record = json!({"documents":["a.md","listed.txt"]});
            docs.list("", &record, "d", report);
            docs.guide("", Path::new("a.md"), None, "a.md", report);
            docs.check(&root, std::iter::empty(), report)
        };
        let mut report = Report::default();
        let found = find(&mut report);
        assert!(report.errors.is_empty(), "{:?}", report.errors);
        let names: Vec<_> = found.iter().map(|d| d.path.to_str().unwrap()).collect();
        assert_eq!(
            names,
            ["a.md", "link/x.txt", "listed.txt", "sub/s.txt", "z.txt"]
        );
        let links = ["link/x.txt", "sub/s.txt", "z.txt"].map(PathBuf::from);
        assert_eq!(found[0].links, BTreeSet::from(links));
        assert_eq!(report.warnings.len(), 8);
        // A repository that cannot be asked stops the commit.
        fs::write(root.join(".git/config"), "[").unwrap();
        find(&mut report);
        assert!(report.errors.iter().any(|e| e.contains("Git ignores")));
    }
}
