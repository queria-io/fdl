//! Dataset dependencies, entity definitions, and `fdl-lock.json` lockfile management.

use crate::disk::{read_object, write_json};
use crate::http_auth::{self, Scope};
use crate::manifest::{
    DEFINITIONS, DEPENDENCIES, DEPENDS_ON, ENTITIES as MANIFEST_ENTITIES, ENTITY, LOCK_SCHEMA,
    Part, SQL, dataset_id, qualified,
};
use crate::project::{LOCKFILE, Project, SOURCE, dependency_name};
use crate::store::{Store, check_location, environment};
use crate::versions::Listed;
use anyhow::{Context, Result, bail, ensure};
use semver::{Version, VersionReq};
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use std::path::PathBuf;
use std::process::Command;

const ENTITIES_KEY: &str = "entities";

type Object = Map<String, Value>;

#[derive(Clone, Debug)]
struct DeclaredDep {
    url: String,
    version: String,
    req: VersionReq,
}

fn lockfile_path(project: &Project) -> PathBuf {
    project.root.join(LOCKFILE)
}

fn validate_url(url: &str, at: &str) -> Result<String> {
    let trimmed = url.trim_end_matches('/');
    let (scheme, rest) = trimmed.split_once("://").unwrap_or_default();
    ensure!(
        matches!(scheme, "https" | "http" | "file") && !rest.is_empty(),
        "{at}: the URL must start with https://, http:// or file://"
    );
    let authority = rest.split('/').next().unwrap_or_default();
    ensure!(
        !rest.contains(|c: char| matches!(c, '?' | '#') || c.is_whitespace() || c.is_control())
            && !authority.contains('@'),
        "{at}: the URL must not include a user, a query, a fragment or spaces"
    );
    Ok(format!("{trimmed}/"))
}

fn declared(source: &Object, key: &str) -> Result<BTreeMap<String, DeclaredDep>> {
    let entries = source.get(key).and_then(Value::as_object);
    let entries = entries.into_iter().flatten();
    entries
        .map(|(name, spec)| {
            let at = format!("{SOURCE}/{key}/{name}");
            ensure!(
                dependency_name(name),
                "{at}: dependency name must match [a-z_][a-z0-9_]* and must not end with _version, _manifest, or _token"
            );
            let obj = spec
                .as_object()
                .with_context(|| format!("{at}: expected {{ \"url\": ..., \"version\": ... }}"))?;
            let url = obj
                .get("url")
                .and_then(Value::as_str)
                .with_context(|| format!("{at}: missing \"url\""))?;
            let url = validate_url(url, &at)?;
            let version = obj
                .get("version")
                .and_then(Value::as_str)
                .with_context(|| format!("{at}: missing \"version\""))?;
            let req = VersionReq::parse(version)
                .with_context(|| format!("{at}: invalid SemVer requirement {version:?}"))?;
            Ok((
                name.clone(),
                DeclaredDep {
                    url,
                    version: version.to_owned(),
                    req,
                },
            ))
        })
        .collect()
}

async fn get(url: &str, key: &str, name: &str, with_data: bool) -> Result<Vec<u8>> {
    let scope = Scope::Dependency(name);
    let found = match http_auth::fetch(url, key, scope).await {
        found if with_data || !refused(&found) => found?,
        found => match location(url, environment("AWS_ENDPOINT_URL").ok().as_deref()) {
            Some(location) => {
                let read = async { Store::open(".".as_ref(), &location).await?.read(key).await };
                let object = read
                    .await
                    .with_context(|| format!("cannot read {url}{key} with the S3 credentials"))?;
                object.map(|object| object.bytes)
            }
            None => found?,
        },
    };
    found.with_context(|| format!("{url}{key} not found"))
}

fn refused(found: &Result<Option<Vec<u8>>>) -> bool {
    match found {
        Ok(found) => found.is_none(),
        Err(err) => err
            .downcast_ref::<http_auth::HttpStatusError>()
            .is_some_and(|e| {
                matches!(
                    e.status,
                    reqwest::StatusCode::UNAUTHORIZED | reqwest::StatusCode::FORBIDDEN
                )
            }),
    }
}

/// Where the S3 endpoint has the dataset at `url`. The credentials go to no other server.
fn location(url: &str, endpoint: Option<&str>) -> Option<String> {
    let path = url
        .strip_prefix(endpoint?.trim_end_matches('/'))?
        .strip_prefix('/')?;
    let location = format!("s3://{path}");
    check_location(&location).is_ok().then_some(location)
}

fn validate_lock_entry(section: &str, name: &str, entry: &Value) -> Result<()> {
    let at = format!("{LOCKFILE}/{section}/{name}");
    ensure!(
        dependency_name(name),
        "{at}: invalid dependency name {name:?}"
    );
    let url = entry["url"]
        .as_str()
        .with_context(|| format!("{at}: missing \"url\""))?;
    let normalized_url = validate_url(url, &at)?;
    ensure!(
        url == normalized_url,
        "{at}: \"url\" must end with '/' and contain no whitespace, query, fragment, or userinfo"
    );
    let version = entry["version"]
        .as_str()
        .with_context(|| format!("{at}: missing \"version\""))?;
    Version::parse(version).with_context(|| format!("{at}: invalid SemVer version {version:?}"))?;
    let commit = entry["commit"]
        .as_str()
        .with_context(|| format!("{at}: missing \"commit\""))?;
    uuid::Uuid::parse_str(commit)
        .with_context(|| format!("{at}: invalid commit UUID {commit:?}"))?;
    let path = entry["path"]
        .as_str()
        .with_context(|| format!("{at}: missing \"path\""))?;
    http_auth::check_url_key(path)
        .with_context(|| format!("{at}: invalid manifest path {path:?}"))?;
    ensure!(
        !path.contains(char::is_whitespace),
        "{at}: manifest path must not contain whitespace"
    );
    if let Some(catalog) = entry.get("catalog").and_then(Value::as_str) {
        let expected = format!("{url}rest/{commit}");
        ensure!(
            catalog == expected,
            "{at}: \"catalog\" ({catalog:?}) does not match expected {expected:?}"
        );
    }
    Ok(())
}

fn read_lock(project: &Project) -> Result<Option<Object>> {
    let path = lockfile_path(project);
    if !path.is_file() {
        return Ok(None);
    }
    let obj = read_object(&path)?;
    crate::descriptions::check_lockfile(&Value::Object(obj.clone()))?;
    for section in ["dependencies", "definitions"] {
        if let Some(entries) = obj.get(section).and_then(Value::as_object) {
            for (name, entry) in entries {
                validate_lock_entry(section, name, entry)?;
            }
        }
    }
    Ok(Some(obj))
}

fn write_lock(project: &Project, lock: &Object) -> Result<()> {
    let val = Value::Object(lock.clone());
    crate::descriptions::check_lockfile(&val)?;
    write_json(&lockfile_path(project), &val)
}

fn empty_lock() -> Object {
    let mut map = Object::new();
    map.insert("$schema".into(), json!(LOCK_SCHEMA));
    map.insert("lockfileVersion".into(), json!(1));
    map
}

/// Resolve one dependency or definition against its remote `datapackage.json`.
async fn resolve_one(
    name: &str,
    dep: &DeclaredDep,
    is_definition: bool,
) -> Result<(Value, Version)> {
    let with_data = !is_definition;
    let list_bytes = get(&dep.url, SOURCE, name, with_data).await?;
    let list: Value = serde_json::from_slice(&list_bytes).context("invalid version list")?;
    let versions = Listed::read(&list).context("no valid versions in version list")?;
    // Skip versions marked `fdl:expired` or `fdl:withdrawn`.
    let chosen = versions
        .iter()
        .filter(|v| v.is_active() && dep.req.matches(&v.number))
        .max_by_key(|v| &v.number)
        .with_context(|| {
            format!(
                "no active version of {} at {} matches {}",
                name, dep.url, dep.version
            )
        })?;
    uuid::Uuid::parse_str(&chosen.commit).context("invalid commit ID")?;
    let manifest_bytes = get(&dep.url, &chosen.path, name, with_data).await?;
    let manifest = chosen.verified(&manifest_bytes)?;
    let ds_id = dataset_id(&manifest).context("upstream manifest has no dataset id")?;
    let hash = chosen
        .hash
        .as_deref()
        .context("upstream catalog entry has no hash")?;
    let mut entry = json!({
        "url": dep.url,
        "requested": dep.version,
        "id": ds_id,
        "version": chosen.number.to_string(),
        "commit": chosen.commit,
        "path": chosen.path,
        "hash": hash,
    });
    if is_definition {
        let entities = manifest.get(MANIFEST_ENTITIES).and_then(Value::as_array);
        let mut names = BTreeSet::new();
        let entities = entities.into_iter().flatten();
        for entity in entities.filter(|e| crate::descriptions::describes(e)) {
            if let Some(n) = entity["name"].as_str() {
                names.insert(n.to_owned());
            }
            for former in entity["fdl:formerNames"].as_array().into_iter().flatten() {
                if let Some(f) = former.as_str() {
                    names.insert(f.to_owned());
                }
            }
        }
        entry[ENTITIES_KEY] = json!(names);
    } else {
        // `catalog` is optional: set only when the upstream publishes Iceberg REST metadata.
        let has_catalog = list["resources"][chosen.position]
            .get("fdl:catalog")
            .and_then(Value::as_str)
            .is_some();
        if has_catalog {
            let rest_cfg = format!("rest/{}/v1/config", chosen.commit);
            if http_auth::fetch(&dep.url, &rest_cfg, Scope::Dependency(name))
                .await?
                .is_some()
            {
                entry["catalog"] = json!(format!("{}rest/{}", dep.url, chosen.commit));
            }
        }
    }
    Ok((entry, chosen.number.clone()))
}

fn lock_entry_satisfies(entry: &Value, dep: &DeclaredDep) -> bool {
    entry["url"].as_str() == Some(dep.url.as_str())
        && entry["requested"].as_str() == Some(dep.version.as_str())
        && entry["version"]
            .as_str()
            .and_then(|v| Version::parse(v).ok())
            .is_some_and(|v| dep.req.matches(&v))
}

/// `fdl dep add <name> <url> [--version <req>] [--definitions]`
pub async fn dep_add(
    project: &Project,
    name: &str,
    url: &str,
    version: Option<&str>,
    is_definition: bool,
) -> Result<(String, Version)> {
    let section_key = if is_definition {
        DEFINITIONS
    } else {
        DEPENDENCIES
    };
    let at = format!("{SOURCE}/{section_key}/{name}");
    ensure!(
        dependency_name(name),
        "{at}: dependency name must match [a-z_][a-z0-9_]* and must not end with _version, _manifest, or _token"
    );
    let url = validate_url(url, &at)?;

    // Default requirement to `^<latest>` when `--version` is omitted.
    let req_str = match version {
        Some(v) => {
            VersionReq::parse(v).with_context(|| format!("invalid SemVer requirement {v:?}"))?;
            v.to_owned()
        }
        None => {
            let list_bytes = get(&url, SOURCE, name, !is_definition).await?;
            let list: Value =
                serde_json::from_slice(&list_bytes).context("invalid version list")?;
            let versions = Listed::read(&list).context("no valid versions in version list")?;
            let latest = Listed::latest(&versions)?;
            format!("^{}", latest.number)
        }
    };

    let dep = DeclaredDep {
        url: url.clone(),
        version: req_str.clone(),
        req: VersionReq::parse(&req_str)?,
    };
    let (locked_entry, resolved_ver) = resolve_one(name, &dep, is_definition).await?;

    let mut source = project.source()?;
    let map = source
        .entry(section_key)
        .or_insert_with(|| json!({}))
        .as_object_mut()
        .with_context(|| format!("{SOURCE}/{section_key} must be an object"))?;
    map.insert(name.to_owned(), json!({ "url": url, "version": req_str }));
    project.write_source(&source)?;

    let mut lock = read_lock(project)?.unwrap_or_else(empty_lock);
    let lock_section = if is_definition {
        "definitions"
    } else {
        "dependencies"
    };
    let entries = lock
        .entry(lock_section)
        .or_insert_with(|| json!({}))
        .as_object_mut()
        .unwrap();
    entries.insert(name.to_owned(), locked_entry);
    write_lock(project, &lock)?;
    Ok((req_str, resolved_ver))
}

/// `fdl dep remove <name> [--definitions]`
pub fn dep_remove(project: &Project, name: &str, is_definition: bool) -> Result<()> {
    let section_key = if is_definition {
        DEFINITIONS
    } else {
        DEPENDENCIES
    };
    let mut source = project.source()?;
    let removed = source
        .get_mut(section_key)
        .and_then(Value::as_object_mut)
        .and_then(|m| m.shift_remove(name));
    if removed.is_none() {
        bail!("no entry {name:?} in {SOURCE}/{section_key}");
    }
    if source
        .get(section_key)
        .and_then(Value::as_object)
        .is_some_and(Map::is_empty)
    {
        source.shift_remove(section_key);
    }
    project.write_source(&source)?;

    if let Some(mut lock) = read_lock(project)? {
        let lock_section = if is_definition {
            "definitions"
        } else {
            "dependencies"
        };
        if let Some(entries) = lock.get_mut(lock_section).and_then(Value::as_object_mut) {
            entries.shift_remove(name);
            if entries.is_empty() {
                lock.shift_remove(lock_section);
            }
        }
        write_lock(project, &lock)?;
    }
    Ok(())
}

/// `fdl dep list`
pub fn dep_list(project: &Project) -> Result<Vec<String>> {
    let source = project.source()?;
    let lock = read_lock(project)?.unwrap_or_else(empty_lock);
    let mut lines = Vec::new();
    for (kind, src_key, lock_key) in [
        ("dependency", DEPENDENCIES, "dependencies"),
        ("definition", DEFINITIONS, "definitions"),
    ] {
        for (name, dep) in declared(&source, src_key)? {
            let locked = lock
                .get(lock_key)
                .and_then(|m| m.get(&name))
                .and_then(|e| e["version"].as_str())
                .unwrap_or("unlocked");
            lines.push(format!(
                "{kind}\t{name}\t{}\t{locked}\t{}",
                dep.version, dep.url
            ));
        }
    }
    Ok(lines)
}

/// `fdl lock [--verify]`: resolve only unlocked or changed declarations, preserving
/// existing locked entries. With `verify`, checks locked hashes and availability online.
pub async fn lock(project: &Project, verify: bool) -> Result<Vec<String>> {
    let source = project.source()?;
    let deps = declared(&source, DEPENDENCIES)?;
    let defs = declared(&source, DEFINITIONS)?;
    let existing = read_lock(project)?.unwrap_or_else(empty_lock);
    let mut next = empty_lock();
    let mut messages = Vec::new();

    for (src_map, lock_key, is_def) in
        [(&deps, "dependencies", false), (&defs, "definitions", true)]
    {
        if src_map.is_empty() {
            continue;
        }
        let mut out = Object::new();
        for (name, dep) in src_map {
            let kept = existing
                .get(lock_key)
                .and_then(|m| m.get(name))
                .filter(|e| lock_entry_satisfies(e, dep));
            let entry = match kept {
                Some(entry) => {
                    if verify {
                        verify_locked(name, entry, is_def).await?;
                    }
                    entry.clone()
                }
                None => {
                    let (entry, ver) = resolve_one(name, dep, is_def)
                        .await
                        .with_context(|| format!("resolving {name}"))?;
                    messages.push(format!("locked {name} at {ver}"));
                    entry
                }
            };
            out.insert(name.clone(), entry);
        }
        next.insert(lock_key.into(), Value::Object(out));
    }

    if !deps.is_empty() || !defs.is_empty() || lockfile_path(project).is_file() {
        write_lock(project, &next)?;
    }
    Ok(messages)
}

async fn verify_locked(name: &str, entry: &Value, is_def: bool) -> Result<()> {
    let url = entry["url"].as_str().context("locked entry missing url")?;
    let path = entry["path"]
        .as_str()
        .context("locked entry missing path")?;
    let expected_hash = entry["hash"]
        .as_str()
        .context("locked entry missing hash")?;
    let expected_ver = entry["version"]
        .as_str()
        .context("locked entry missing version")?;
    let expected_commit = entry["commit"]
        .as_str()
        .context("locked entry missing commit")?;
    let expected_id = entry["id"].as_str().context("locked entry missing id")?;
    let list_bytes = get(url, SOURCE, name, !is_def).await?;
    let list: Value = serde_json::from_slice(&list_bytes).context("invalid version list")?;
    let versions = Listed::read(&list)?;
    let found = Listed::find(&versions, expected_ver)
        .with_context(|| format!("locked version {expected_ver} of {name} is unavailable"))?;
    ensure!(
        found.commit == expected_commit && found.path == path,
        "locked commit or path for {name}@{expected_ver} does not match host catalog"
    );
    let manifest_bytes = get(url, path, name, !is_def).await?;
    let actual_hash = format!("sha256:{}", hex::encode(Sha256::digest(&manifest_bytes)));
    ensure!(
        actual_hash == expected_hash && found.hash.as_deref() == Some(expected_hash),
        "hash mismatch for locked {name}@{expected_ver}"
    );
    let manifest = found.verified(&manifest_bytes)?;
    ensure!(
        dataset_id(&manifest) == Some(expected_id),
        "dataset id mismatch for locked {name}@{expected_ver}"
    );
    if !is_def && let Some(catalog) = entry.get("catalog").and_then(Value::as_str) {
        let expected_catalog = format!("{url}rest/{expected_commit}");
        ensure!(
            catalog == expected_catalog,
            "locked catalog URL {catalog:?} for {name} does not match {expected_catalog:?}"
        );
        let rest_cfg = format!("rest/{expected_commit}/v1/config");
        ensure!(
            http_auth::fetch(url, &rest_cfg, Scope::Dependency(name))
                .await?
                .is_some(),
            "locked catalog endpoint {catalog} is unavailable"
        );
    }
    Ok(())
}

/// `fdl update [name...]`: re-resolve named (or all) dependencies to the highest
/// matching versions and update `fdl-lock.json`.
pub async fn update(project: &Project, targets: &[String]) -> Result<Vec<String>> {
    let source = project.source()?;
    let deps = declared(&source, DEPENDENCIES)?;
    let defs = declared(&source, DEFINITIONS)?;
    for target in targets {
        ensure!(
            deps.contains_key(target) || defs.contains_key(target),
            "unknown dependency or definition {target:?}"
        );
    }
    let existing = read_lock(project)?.unwrap_or_else(empty_lock);
    let mut next = empty_lock();
    let mut messages = Vec::new();

    for (src_map, lock_key, is_def) in
        [(&deps, "dependencies", false), (&defs, "definitions", true)]
    {
        if src_map.is_empty() {
            continue;
        }
        let mut out = Object::new();
        for (name, dep) in src_map {
            let should_update = targets.is_empty() || targets.iter().any(|t| t == name);
            let old = existing.get(lock_key).and_then(|m| m.get(name));
            let entry = if !should_update
                && let Some(prev) = old
                && lock_entry_satisfies(prev, dep)
            {
                prev.clone()
            } else {
                let (entry, ver) = resolve_one(name, dep, is_def)
                    .await
                    .with_context(|| format!("updating {name}"))?;
                if let Some(old_id) = old.and_then(|e| e["id"].as_str())
                    && entry["id"].as_str() != Some(old_id)
                {
                    bail!(
                        "{name} at {} changed dataset id from {old_id} to {}: remove and re-add it if this is intentional",
                        dep.url,
                        entry["id"].as_str().unwrap_or("<missing>")
                    );
                }
                let old_ver = old.and_then(|e| e["version"].as_str());
                if old_ver != Some(&ver.to_string()) {
                    match old_ver {
                        Some(prev) => messages.push(format!("updated {name}: {prev} -> {ver}")),
                        None => messages.push(format!("locked {name} at {ver}")),
                    }
                }
                entry
            };
            out.insert(name.clone(), entry);
        }
        next.insert(lock_key.into(), Value::Object(out));
    }

    write_lock(project, &next)?;
    Ok(messages)
}

/// Offline environment variables from `fdl-lock.json` (`fdl env` / `fdl run`).
/// Never includes secret tokens from `credentials.toml`.
pub fn env_vars(project: &Project) -> Result<Vec<(String, String)>> {
    let lock = read_lock(project)?.context("fdl-lock.json not found: run `fdl lock` first")?;
    let mut vars = Vec::new();
    if let Some(deps) = lock.get("dependencies").and_then(Value::as_object) {
        for (name, entry) in deps {
            let upper = name.to_uppercase();
            let url = entry["url"].as_str().context("locked entry missing url")?;
            let path = entry["path"]
                .as_str()
                .context("locked entry missing path")?;
            let version = entry["version"]
                .as_str()
                .context("locked entry missing version")?;
            let commit = entry["commit"]
                .as_str()
                .context("locked entry missing commit")?;
            if entry.get("catalog").and_then(Value::as_str).is_some() {
                vars.push((format!("FDL_DEP_{upper}"), format!("{url}rest/{commit}")));
            }
            vars.push((format!("FDL_DEP_{upper}_MANIFEST"), format!("{url}{path}")));
            vars.push((format!("FDL_DEP_{upper}_VERSION"), version.to_owned()));
        }
    }
    Ok(vars)
}

/// `fdl run -- <command...>`: inject dependency env vars offline and run command.
pub fn run_command(project: &Project, command: &[String]) -> Result<i32> {
    ensure!(!command.is_empty(), "expected a command after `--`");
    let vars = env_vars(project)?;
    let status = Command::new(&command[0])
        .args(&command[1..])
        .envs(vars)
        .status()
        .with_context(|| format!("failed to execute {:?}", command[0]))?;
    Ok(status.code().unwrap_or(1))
}

/// Convert a locked entry into the commit manifest format (`name`, `url`, `id`, `version`, `commit`, `hash`, optional `entities`).
fn to_manifest_entry(name: &str, locked: &Value, include_entities: bool) -> Object {
    let mut obj = Object::new();
    obj.insert("name".into(), json!(name));
    for key in ["url", "id", "version", "commit", "hash"] {
        if let Some(v) = locked.get(key) {
            obj.insert(key.into(), v.clone());
        }
    }
    if include_entities && let Some(entities) = locked.get(ENTITIES_KEY) {
        obj.insert(ENTITIES_KEY.into(), entities.clone());
    }
    obj
}

fn definers(
    project: &Project,
    source: &Object,
    published: Option<&Object>,
) -> Result<(Vec<Object>, Vec<String>)> {
    let lock = read_lock(project)?;
    let earlier = published.and_then(|p| p.get(DEFINITIONS)?.as_array());
    let mut found = Vec::new();
    let mut unknown = Vec::new();
    for (name, dep) in declared(source, DEFINITIONS)? {
        if let Some(entry) = lock
            .as_ref()
            .and_then(|l| l.get("definitions"))
            .and_then(|d| d.get(&name))
            .filter(|e| lock_entry_satisfies(e, &dep))
        {
            found.push(to_manifest_entry(&name, entry, true));
        } else if let Some(entry) = earlier
            .into_iter()
            .flatten()
            .find(|e| e["name"] == name && e["url"] == dep.url)
            .and_then(Value::as_object)
        {
            found.push(entry.clone());
        } else {
            unknown.push(name);
        }
    }
    Ok((found, unknown))
}

fn names(definer: &Object) -> impl Iterator<Item = &str> {
    let names = definer.get(ENTITIES_KEY).and_then(Value::as_array);
    names.into_iter().flatten().filter_map(Value::as_str)
}

/// The identifiers that other datasets define, with the names of those datasets.
pub fn defined(
    project: &Project,
    source: &Object,
    published: Option<&Object>,
) -> Result<BTreeMap<String, Vec<String>>> {
    let mut out = BTreeMap::<_, Vec<_>>::new();
    for definer in definers(project, source, published)?.0 {
        let dataset = definer["name"].as_str().unwrap_or_default();
        for name in names(&definer).collect::<BTreeSet<_>>() {
            let datasets = out.entry(name.to_owned()).or_default();
            datasets.push(dataset.to_owned());
        }
    }
    Ok(out)
}

fn define(
    project: &Project,
    source: &Object,
    manifest: &mut Object,
    part: Option<Part>,
    published: Option<&Object>,
) -> Result<()> {
    let definers = match part {
        Some(Part::Data) => {
            let entries = published.and_then(|p| p.get(DEFINITIONS)?.as_array());
            entries
                .into_iter()
                .flatten()
                .filter_map(|e| e.as_object().cloned())
                .collect()
        }
        Some(Part::Meta) => definers(project, source, published)?.0,
        None => {
            let (found, unknown) = definers(project, source, None)?;
            ensure!(
                unknown.is_empty(),
                "fdl-lock.json is missing or out of date for definitions {}: run `fdl lock`",
                unknown.join(", ")
            );
            found
        }
    };
    write_definitions(manifest, definers);
    Ok(())
}

/// Keep of `definers` what the columns of `manifest` use.
pub fn write_definitions(manifest: &mut Object, definers: Vec<Object>) {
    let list = |value: Option<&Value>| value.and_then(Value::as_array).cloned().unwrap_or_default();
    let text = |value: &Value| value.as_str().map(str::to_owned);
    let mut used: BTreeSet<_> = { list(manifest.get("resources")).into_iter() }
        .flat_map(|table| list(table["schema"].get("fields")))
        .filter_map(|field| {
            field
                .get(ENTITY)
                .or_else(|| field.get("entity"))
                .and_then(text)
        })
        .collect();
    // The definition of the dataset itself comes first. One with a register alone
    // leaves the description to the other dataset.
    for entity in list(
        manifest
            .get(MANIFEST_ENTITIES)
            .or_else(|| manifest.get(ENTITIES_KEY)),
    ) {
        if crate::descriptions::describes(&entity) {
            used.remove(entity["name"].as_str().unwrap_or_default());
        }
    }
    let entries = definers.into_iter().filter_map(|mut definer| {
        let names: BTreeSet<_> = { names(&definer) }
            .filter(|name| used.contains(*name))
            .map(str::to_owned)
            .collect();
        definer.insert(ENTITIES_KEY.into(), json!(names));
        (!names.is_empty()).then_some(definer)
    });
    let entries: Vec<_> = entries.collect();
    manifest.shift_remove(DEFINITIONS);
    if !entries.is_empty() {
        manifest.insert(DEFINITIONS.into(), json!(entries));
    }
}

/// Verify `fdl-lock.json` against `datapackage.json` and attach locked versions
/// into `fdl:dependencies` and `fdl:definitions` of the commit manifest.
pub fn attach(
    project: &Project,
    manifest: &mut Object,
    part: Option<Part>,
    published: Option<&Object>,
) -> Result<()> {
    let source = project.source()?;
    define(project, &source, manifest, part, published)?;
    if part == Some(Part::Meta) {
        copy(published, manifest);
        return Ok(());
    }
    let deps = declared(&source, DEPENDENCIES)?;
    let defs = declared(&source, DEFINITIONS)?;
    let lock = read_lock(project)?;

    // Check for stale entries in fdl-lock.json if lockfile exists.
    if let Some(lock_obj) = &lock {
        if let Some(locked_deps) = lock_obj.get("dependencies").and_then(Value::as_object) {
            for name in locked_deps.keys() {
                ensure!(
                    deps.contains_key(name),
                    "fdl-lock.json has stale dependency {name:?} not in {SOURCE}: run `fdl lock`"
                );
            }
        }
        if let Some(locked_defs) = lock_obj.get("definitions").and_then(Value::as_object) {
            for name in locked_defs.keys() {
                ensure!(
                    defs.contains_key(name),
                    "fdl-lock.json has stale definition {name:?} not in {SOURCE}: run `fdl lock`"
                );
            }
        }
    }

    let mut entries = Vec::new();
    for (name, dep) in &deps {
        let locked = lock
            .as_ref()
            .and_then(|l| l.get("dependencies"))
            .and_then(|m| m.get(name))
            .filter(|e| lock_entry_satisfies(e, dep))
            .with_context(|| {
                format!("fdl-lock.json is missing or out of date for dependency {name:?}: run `fdl lock`")
            })?;
        entries.push(Value::Object(to_manifest_entry(name, locked, false)));
    }
    manifest.shift_remove(DEPENDENCIES);
    if !entries.is_empty() {
        manifest.insert(DEPENDENCIES.into(), Value::Array(entries));
    }

    let resources = manifest["resources"].as_array_mut();
    let mut tables: Vec<_> = { resources.into_iter().flatten() }
        .filter_map(Value::as_object_mut)
        .filter(|table| !crate::manifest::is_document(table))
        .collect();
    let key = |table: &Object| table["name"].as_str().map(qualified).unwrap_or_default();
    let names = { tables.iter() }
        .map(|table| (key(table).to_lowercase(), key(table)))
        .collect();
    let with_sql = { source.get("fdl:dbt") }.is_some_and(|dbt| dbt["sql"] == true);
    let read = match source.get("fdl:dbt").and_then(|c| c["manifest"].as_str()) {
        Some(path) => read_tables(&read_object(&project.root.join(path))?, &deps, &names),
        None => BTreeMap::new(),
    };
    for table in &mut tables {
        table.shift_remove(DEPENDENCIES);
        table.shift_remove(DEPENDS_ON);
        table.shift_remove(SQL);
        if let Some(read) = read.get(&key(table).to_lowercase()) {
            if !read.upstreams.is_empty() {
                table.insert(DEPENDENCIES.into(), json!(read.upstreams));
            }
            if !read.own.is_empty() {
                table.insert(DEPENDS_ON.into(), json!(read.own));
            }
            if let Some(sql) = read.sql.as_ref().filter(|_| with_sql) {
                table.insert(SQL.into(), json!(sql));
            }
        }
    }
    Ok(())
}

/// Give `to` the dependencies of `from`, whose data it has.
pub fn copy(from: Option<&Object>, to: &mut Object) {
    to.shift_remove(DEPENDENCIES);
    let entries = from.and_then(|from| from.get(DEPENDENCIES)).cloned();
    to.extend(entries.map(|entries| (DEPENDENCIES.to_owned(), entries)));
}

#[derive(Default)]
struct Read {
    upstreams: BTreeSet<String>,
    own: BTreeSet<String>,
    sql: Option<String>,
}

fn read_tables(
    dbt: &Object,
    declared: &BTreeMap<String, DeclaredDep>,
    names: &BTreeMap<String, String>,
) -> BTreeMap<String, Read> {
    let nothing = json!({});
    let nodes = dbt.get("nodes").unwrap_or(&nothing);
    let sources = dbt.get("sources").unwrap_or(&nothing);
    let name = |node: &Value| {
        let schema = node["schema"].as_str().unwrap_or_default();
        let alias = { node["alias"].as_str() }.filter(|s| !s.is_empty());
        let name = alias.or_else(|| node["name"].as_str()).unwrap_or_default();
        format!("{schema}.{name}").to_lowercase()
    };
    let next = |id: &str| {
        let next = nodes[id]["depends_on"]["nodes"].as_array();
        next.into_iter().flatten().filter_map(Value::as_str)
    };
    let mut out = BTreeMap::new();
    for (id, node) in nodes.as_object().into_iter().flatten() {
        if node["resource_type"] != "model" {
            continue;
        }
        let mut read = Read::default();
        let mut seen = BTreeSet::new();
        let mut pending = vec![id.as_str()];
        while let Some(id) = pending.pop() {
            if !seen.insert(id) {
                continue;
            }
            let source = &sources[id];
            let part = |key: &str| source[key].as_str().unwrap_or_default();
            if declared.contains_key(part("database")) {
                let [schema, table] = [part("schema"), part("identifier")];
                let table = format!("{}.{schema}.{table}", part("database"));
                read.upstreams.insert(table);
            }
            pending.extend(next(id));
        }
        let mut seen = BTreeSet::from([id.as_str()]);
        let mut pending: Vec<_> = next(id).collect();
        while let Some(id) = pending.pop() {
            if !seen.insert(id) {
                continue;
            }
            match names.get(&name(&nodes[id])) {
                Some(table) => {
                    read.own.insert(table.clone());
                }
                None => pending.extend(next(id)),
            }
        }
        let sql = (node["language"] != "python").then_some(&node["compiled_code"]);
        let sql = sql.and_then(Value::as_str).map(str::trim);
        read.sql = sql.filter(|sql| !sql.is_empty()).map(str::to_owned);
        out.insert(name(node), read);
    }
    out
}

/// What makes a dependency another one. A newer version of the same dataset is
/// no change by itself: it goes out with the data that it changes.
pub fn identities(manifest: &Object, key: &str) -> Vec<Value> {
    let entries = manifest.get(key).and_then(Value::as_array);
    let entries = entries.into_iter().flatten();
    entries
        .map(|e| {
            let id = e.get("id").or_else(|| e.get("fdl:id"));
            json!({"name": e["name"], "id": id, ENTITIES_KEY: e[ENTITIES_KEY]})
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn credentials_go_only_to_the_endpoint() {
        let at = |url, endpoint| location(url, Some(endpoint));
        let shop = "https://data.example.com/datasets/acme/shop/";
        let found = Some("s3://datasets/acme/shop/".to_owned());
        assert_eq!(at(shop, "https://data.example.com"), found);
        assert_eq!(at(shop, "https://data.example.com/"), found);
        assert_eq!(at(shop, "https://data.example.co"), None);
        assert_eq!(at(shop, "http://data.example.com"), None);
        assert_eq!(
            at("https://data.example.com/", "https://data.example.com"),
            None
        );
        assert_eq!(location(shop, None), None);
    }

    #[test]
    fn urls_and_reserved_names_are_validated() {
        let read = |name: &str, url: &str, ver: &str| {
            declared(
                json!({DEPENDENCIES: {name: {"url": url, "version": ver}}})
                    .as_object()
                    .unwrap(),
                DEPENDENCIES,
            )
        };
        let ok = read("shop", "https://example.com/shop", "^2.0.0").unwrap();
        assert_eq!(ok["shop"].url, "https://example.com/shop/");
        for (name, url, ver) in [
            ("shop", "https://me:secret@example.com/shop", "^1.0.0"),
            ("shop", "https://example.com/shop?key=1", "^1.0.0"),
            ("shop", "s3://bucket/shop", "^1.0.0"),
            ("shop", "https://example.com/shop\nPATH=/tmp", "^1.0.0"),
            ("shop", "../shop", "^1.0.0"),
            ("a.b", "https://example.com/shop", "^1.0.0"),
            ("x_version", "https://example.com/shop", "^1.0.0"),
            ("x_manifest", "https://example.com/shop", "^1.0.0"),
            ("x_token", "https://example.com/shop", "^1.0.0"),
            ("shop", "https://example.com/shop", "not-semver"),
        ] {
            assert!(read(name, url, ver).is_err(), "{name} {url} {ver}");
        }
    }

    #[test]
    fn models_read_tables_through_other_models() {
        let model = |alias: &str, on: &[&str]| json!({"resource_type": "model", "schema": "main", "alias": alias, "depends_on": {"nodes": on}});
        let source =
            |db: &str, table: &str| json!({"database": db, "schema": "s", "identifier": table});
        let dbt = json!({
            "nodes": {
                "model.stg": model("stg", &["source.a", "source.file", "model.base"]),
                "model.base": model("base", &["seed.x"]),
                "model.mart": model("Mart", &["model.stg", "source.b"]),
                "model.last": model("last", &["model.mart"]),
                "seed.x": {"resource_type": "seed"},
            },
            "sources": {
                "source.a": source("shop", "a"),
                "source.b": source("shop", "b"),
                "source.file": source("other", "c"),
            },
        });
        let dep = DeclaredDep {
            url: "https://example.com/shop/".into(),
            version: "^1.0.0".into(),
            req: VersionReq::parse("^1.0.0").unwrap(),
        };
        let declared = BTreeMap::from([("shop".to_owned(), dep)]);
        let names = ["main.Mart", "main.base", "main.last"];
        let names = names.map(|n| (n.to_lowercase(), n.to_owned())).into();
        let read = read_tables(dbt.as_object().unwrap(), &declared, &names);
        let show = |part: fn(&Read) -> &BTreeSet<String>| {
            let shown = read.iter().filter(|(_, r)| !part(r).is_empty());
            json!(shown.map(|(k, r)| (k, part(r))).collect::<BTreeMap<_, _>>())
        };
        assert_eq!(
            show(|r| &r.upstreams),
            json!({
                "main.last": ["shop.s.a", "shop.s.b"],
                "main.mart": ["shop.s.a", "shop.s.b"],
                "main.stg": ["shop.s.a"]
            })
        );
        assert_eq!(
            show(|r| &r.own),
            json!({
                "main.last": ["main.Mart"],
                "main.mart": ["main.base"],
                "main.stg": ["main.base"]
            })
        );
    }
}
