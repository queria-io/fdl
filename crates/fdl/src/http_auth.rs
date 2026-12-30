//! HTTP authentication for reading private and enterprise FDL hosts.
//!
//! Enforces strict credential scoping:
//! 1. `FDL_DEP_<NAME>_TOKEN` (only for the named dependency)
//! 2. `FDL_TOKEN` (only for `--from <URL>`, never for dependencies)
//! 3. `~/.config/fdl/credentials.toml` (or `FDL_CREDENTIALS_FILE`), matched by
//!    exact origin (scheme, case-insensitive host, effective port) and `/`
//!    path-segment boundary (longest matching path wins).
//!
//! Credentials are never sent over plain `http://` except to `localhost`
//! (including `127.0.0.1` and `[::1]`), and never forwarded across host,
//! scheme, or port redirects.

use crate::disk::from_file_url;
use crate::store::{RETRIES, check_key, note_retry};
use anyhow::{Context, Result, bail, ensure};
use reqwest::header::{AUTHORIZATION, HeaderMap, HeaderName, HeaderValue, LOCATION};
use reqwest::{Client, StatusCode};
use std::collections::{BTreeMap, HashMap};
use std::env;
use std::fmt;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{LazyLock, Mutex};
use std::time::Duration;
use url::Url;

const MAX_REDIRECTS: usize = 10;

/// Per-process cache of `credential_process` command outputs so the external
/// command is executed at most once per CLI invocation.
static PROCESS_CACHE: LazyLock<Mutex<HashMap<Vec<String>, String>>> =
    LazyLock::new(|| Mutex::new(HashMap::new()));

/// Typed HTTP status error returned on non-success responses (excluding 404).
/// Always carries a query-stripped URL.
#[derive(Debug)]
pub struct HttpStatusError {
    pub status: StatusCode,
    pub url: String,
}

impl fmt::Display for HttpStatusError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "HTTP {} reading {}", self.status, self.url)
    }
}

impl std::error::Error for HttpStatusError {}

/// Strip query string, fragment, and userinfo from a URL before printing it in
/// error messages or retry warnings so signed redirect URLs never leak.
pub fn redact_url(url: &Url) -> String {
    let mut clean = url.clone();
    clean.set_query(None);
    clean.set_fragment(None);
    let _ = clean.set_username("");
    let _ = clean.set_password(None);
    clean.to_string()
}

/// Controls which environment variable tokens are eligible for a request.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Scope<'a> {
    /// Single-host `--from <URL>` command: `FDL_TOKEN` and `credentials.toml`.
    FromHost,
    /// Named dependency / definition: `FDL_DEP_<NAME>_TOKEN` and `credentials.toml` (`FDL_TOKEN` is never used).
    Dependency(&'a str),
}

#[derive(Clone, Default, PartialEq, Eq)]
pub struct CredentialEntry {
    pub token: Option<String>,
    pub headers: BTreeMap<String, String>,
    pub credential_process: Option<Vec<String>>,
}

impl fmt::Debug for CredentialEntry {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let headers: BTreeMap<&String, &str> =
            self.headers.keys().map(|k| (k, "[REDACTED]")).collect();
        f.debug_struct("CredentialEntry")
            .field("token", &self.token.as_ref().map(|_| "[REDACTED]"))
            .field("headers", &headers)
            .field(
                "credential_process",
                &self
                    .credential_process
                    .as_ref()
                    .map(|c| c.first().map(String::as_str).unwrap_or("[EMPTY]")),
            )
            .finish()
    }
}

#[derive(Clone, PartialEq, Eq)]
pub enum ResolvedAuth {
    None,
    Bearer(String),
    Headers(BTreeMap<String, String>),
}

impl fmt::Debug for ResolvedAuth {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::None => f.write_str("ResolvedAuth::None"),
            Self::Bearer(_) => f.write_str("ResolvedAuth::Bearer([REDACTED])"),
            Self::Headers(map) => {
                let redacted: BTreeMap<&String, &str> =
                    map.keys().map(|k| (k, "[REDACTED]")).collect();
                f.debug_tuple("ResolvedAuth::Headers")
                    .field(&redacted)
                    .finish()
            }
        }
    }
}

/// How requests to a host authenticate, without the secret values.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum AuthKind {
    Bearer,
    /// The names of the headers to send.
    Headers(Vec<String>),
}

/// Reject percent-encoded traversal (`%2e`, `%2f`, `%5c`), queries, fragments,
/// or control characters in a host-relative key.
pub fn check_url_key(key: &str) -> Result<()> {
    check_key(key)?;
    ensure!(
        !key.contains(|c: char| matches!(c, '?' | '#') || c.is_control()),
        "invalid path {key:?}: must not contain query, fragment, or control characters"
    );
    let lower = key.to_ascii_lowercase();
    for forbidden in ["%2e", "%2f", "%5c"] {
        ensure!(
            !lower.contains(forbidden),
            "invalid path {key:?}: encoded path traversal is not allowed"
        );
    }
    Ok(())
}

/// Read an object at `<root_url><key>` (supporting `file://`, `https://`, `http://`).
/// Returns `Ok(None)` on 404 / NotFound.
pub async fn fetch(root_url: &str, key: &str, scope: Scope<'_>) -> Result<Option<Vec<u8>>> {
    check_url_key(key)?;
    if let Some(dir) = from_file_url(root_url) {
        return match fs::read(dir.join(key)) {
            Ok(data) => Ok(Some(data)),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(e) => Err(e).with_context(|| format!("cannot read {root_url}{key}")),
        };
    }
    let normalized_root = format!("{}/", root_url.trim_end_matches('/'));
    let base =
        Url::parse(&normalized_root).with_context(|| format!("invalid root URL {root_url:?}"))?;
    let full = format!("{normalized_root}{key}");
    let url = Url::parse(&full).with_context(|| format!("invalid URL {full:?}"))?;
    ensure!(
        match_prefix(&url, &base).is_some(),
        "path {key:?} escapes dataset root {}",
        redact_url(&base)
    );
    let (auth, allowed_prefix) = resolve_with_prefix(&url, &base, scope)?;
    get_with_auth(&url, &auth, allowed_prefix.as_ref()).await
}

/// How `root_url` authenticates under `scope`, if credentials are configured for it
/// (without executing `credential_process` or returning raw secrets).
pub fn auth_kind(root_url: &str, scope: Scope<'_>) -> Option<AuthKind> {
    let url = Url::parse(root_url).ok()?;
    if !is_transport_safe(&url) {
        return None;
    }
    let env_token = match scope {
        Scope::Dependency(name) => non_empty_env(&format!("FDL_DEP_{}_TOKEN", name.to_uppercase())),
        Scope::FromHost => non_empty_env("FDL_TOKEN"),
    };
    if env_token.is_some() {
        return Some(AuthKind::Bearer);
    }
    let entries = load_credentials_file().ok().flatten()?;
    let entry = match_entry(&url, &entries)?;
    if entry.token.is_none() && !entry.headers.is_empty() {
        return Some(AuthKind::Headers(entry.headers.keys().cloned().collect()));
    }
    (entry.token.is_some() || entry.credential_process.is_some()).then_some(AuthKind::Bearer)
}

/// Resolve credentials and the exact URL prefix within which those credentials
/// may be sent (including on same-host redirects).
fn resolve_with_prefix(
    url: &Url,
    root: &Url,
    scope: Scope<'_>,
) -> Result<(ResolvedAuth, Option<Url>)> {
    if !matches!(url.scheme(), "https" | "http") {
        return Ok((ResolvedAuth::None, None));
    }
    let env_token = match scope {
        Scope::Dependency(name) => {
            let var = format!("FDL_DEP_{}_TOKEN", name.to_uppercase());
            non_empty_env(&var)
        }
        Scope::FromHost => non_empty_env("FDL_TOKEN"),
    };
    if let Some(token) = env_token {
        if !is_transport_safe(url) {
            return Ok((ResolvedAuth::None, None));
        }
        return Ok((ResolvedAuth::Bearer(token), Some(root.clone())));
    }
    let Some(entries) = load_credentials_file()? else {
        return Ok((ResolvedAuth::None, None));
    };
    let Some((matched_prefix, entry)) = match_entry_with_prefix(url, &entries) else {
        return Ok((ResolvedAuth::None, None));
    };
    if !is_transport_safe(url) {
        return Ok((ResolvedAuth::None, None));
    }
    if let Some(token) = &entry.token {
        return Ok((ResolvedAuth::Bearer(token.clone()), Some(matched_prefix)));
    }
    if !entry.headers.is_empty() {
        return Ok((
            ResolvedAuth::Headers(entry.headers.clone()),
            Some(matched_prefix),
        ));
    }
    if let Some(cmd) = &entry.credential_process {
        let token = run_credential_process(cmd)?;
        return Ok((ResolvedAuth::Bearer(token), Some(matched_prefix)));
    }
    Ok((ResolvedAuth::None, None))
}

fn non_empty_env(name: &str) -> Option<String> {
    env::var(name).ok().filter(|v| !v.is_empty())
}

/// Plain `http://` is permitted ONLY for `localhost` (including `127.0.0.1` and `[::1]`).
pub fn is_transport_safe(url: &Url) -> bool {
    match url.scheme() {
        "https" => true,
        "http" => url.host_str().is_some_and(|host| {
            host.eq_ignore_ascii_case("localhost") || matches!(host, "127.0.0.1" | "[::1]" | "::1")
        }),
        _ => false,
    }
}

/// Exact origin match (scheme, case-insensitive host, effective port).
pub fn same_origin(a: &Url, b: &Url) -> bool {
    a.scheme() == b.scheme()
        && a.host_str()
            .zip(b.host_str())
            .is_some_and(|(ha, hb)| ha.eq_ignore_ascii_case(hb))
        && a.port_or_known_default() == b.port_or_known_default()
}

/// Match `target` against configured `prefix` on exact origin and `/` path boundary.
/// Returns the matched prefix length for longest-prefix selection.
pub fn match_prefix(target: &Url, prefix: &Url) -> Option<usize> {
    if !same_origin(target, prefix) {
        return None;
    }
    let norm = prefix.path().trim_end_matches('/');
    if norm.is_empty() {
        return Some(1);
    }
    let tpath = target.path();
    if tpath == norm || tpath.starts_with(&format!("{norm}/")) {
        Some(norm.len() + 1)
    } else {
        None
    }
}

fn match_entry<'a>(
    target: &Url,
    entries: &'a BTreeMap<String, CredentialEntry>,
) -> Option<&'a CredentialEntry> {
    match_entry_with_prefix(target, entries).map(|(_, entry)| entry)
}

fn match_entry_with_prefix<'a>(
    target: &Url,
    entries: &'a BTreeMap<String, CredentialEntry>,
) -> Option<(Url, &'a CredentialEntry)> {
    entries
        .iter()
        .filter_map(|(prefix_str, entry)| {
            let prefix = Url::parse(prefix_str).ok()?;
            let score = match_prefix(target, &prefix)?;
            Some((score, prefix, entry))
        })
        .max_by_key(|(score, _, _)| *score)
        .map(|(_, prefix, entry)| (prefix, entry))
}

fn credentials_path() -> Option<PathBuf> {
    if let Some(custom) = non_empty_env("FDL_CREDENTIALS_FILE") {
        return Some(PathBuf::from(custom));
    }
    let home = non_empty_env("HOME").or_else(|| non_empty_env("USERPROFILE"))?;
    Some(
        PathBuf::from(home)
            .join(".config")
            .join("fdl")
            .join("credentials.toml"),
    )
}

fn load_credentials_file() -> Result<Option<BTreeMap<String, CredentialEntry>>> {
    let Some(path) = credentials_path() else {
        return Ok(None);
    };
    if !path.is_file() {
        return Ok(None);
    }
    check_permissions(&path)?;
    let text = fs::read_to_string(&path)
        .with_context(|| format!("cannot read credentials file {}", path.display()))?;
    let parsed = parse_credentials_toml(&text)
        .with_context(|| format!("invalid credentials file {}", path.display()))?;
    Ok(Some(parsed))
}

#[cfg(unix)]
fn check_permissions(path: &Path) -> Result<()> {
    use std::os::unix::fs::PermissionsExt;
    let mode = fs::metadata(path)?.permissions().mode();
    if mode & 0o077 != 0 {
        bail!(
            "credentials file {} is readable by group or others (mode {:o}); run `chmod 600 {}`",
            path.display(),
            mode & 0o777,
            path.display()
        );
    }
    Ok(())
}

#[cfg(not(unix))]
fn check_permissions(_path: &Path) -> Result<()> {
    Ok(())
}

fn run_credential_process(cmd: &[String]) -> Result<String> {
    ensure!(!cmd.is_empty(), "credential_process must not be empty");
    let key = cmd.to_vec();
    if let Ok(cache) = PROCESS_CACHE.lock()
        && let Some(cached) = cache.get(&key)
    {
        return Ok(cached.clone());
    }
    let output = Command::new(&cmd[0])
        .args(&cmd[1..])
        .output()
        .with_context(|| format!("failed to run credential_process {:?}", cmd[0]))?;
    // Do not include stderr from the external process in returned errors.
    ensure!(
        output.status.success(),
        "credential_process {:?} exited with {}",
        cmd[0],
        output.status
    );
    let token = String::from_utf8(output.stdout)
        .context("credential_process output is not UTF-8")?
        .trim()
        .to_owned();
    ensure!(
        !token.is_empty(),
        "credential_process returned an empty token"
    );
    if let Ok(mut cache) = PROCESS_CACHE.lock() {
        cache.insert(key, token.clone());
    }
    Ok(token)
}

async fn get_with_auth(
    origin_url: &Url,
    auth: &ResolvedAuth,
    allowed_prefix: Option<&Url>,
) -> Result<Option<Vec<u8>>> {
    let client = Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .build()?;
    let mut attempt = 0usize;
    loop {
        match get_once(&client, origin_url, auth, allowed_prefix).await {
            Ok(Some(bytes)) => return Ok(Some(bytes)),
            Ok(None) => return Ok(None),
            Err((err, retryable)) if retryable && attempt < RETRIES => {
                let wait = Duration::from_secs(1u64 << attempt);
                note_retry(wait, &err);
                tokio::time::sleep(wait).await;
                attempt += 1;
            }
            Err((err, _)) => return Err(err),
        }
    }
}

async fn get_once(
    client: &Client,
    origin_url: &Url,
    auth: &ResolvedAuth,
    allowed_prefix: Option<&Url>,
) -> std::result::Result<Option<Vec<u8>>, (anyhow::Error, bool)> {
    let mut current = origin_url.clone();
    for _ in 0..=MAX_REDIRECTS {
        let mut req = client.get(current.clone());
        // Only attach credentials on exact origin, safe transport, AND matching path prefix.
        let path_allowed =
            allowed_prefix.is_some_and(|prefix| match_prefix(&current, prefix).is_some());
        if same_origin(&current, origin_url) && is_transport_safe(&current) && path_allowed {
            let headers = auth_headers(auth).map_err(|e| (e, false))?;
            req = req.headers(headers);
        }
        let resp = req.send().await.map_err(|e| {
            let sanitized = e.without_url();
            (
                anyhow::Error::new(sanitized)
                    .context(format!("cannot read {}", redact_url(&current))),
                true,
            )
        })?;
        let status = resp.status();
        if status.is_redirection() {
            let loc = resp
                .headers()
                .get(LOCATION)
                .and_then(|v| v.to_str().ok())
                .ok_or_else(|| {
                    (
                        anyhow::anyhow!(
                            "redirect from {} without Location header",
                            redact_url(&current)
                        ),
                        false,
                    )
                })?;
            current = current
                .join(loc)
                .map_err(|e| (anyhow::Error::new(e), false))?;
            continue;
        }
        if status == StatusCode::NOT_FOUND {
            return Ok(None);
        }
        if status.is_server_error() || status == StatusCode::TOO_MANY_REQUESTS {
            return Err((
                anyhow::Error::new(HttpStatusError {
                    status,
                    url: redact_url(&current),
                }),
                true,
            ));
        }
        if !status.is_success() {
            return Err((
                anyhow::Error::new(HttpStatusError {
                    status,
                    url: redact_url(&current),
                }),
                false,
            ));
        }
        let bytes = resp.bytes().await.map_err(|e| {
            let sanitized = e.without_url();
            (
                anyhow::Error::new(sanitized)
                    .context(format!("cannot read {}", redact_url(&current))),
                true,
            )
        })?;
        return Ok(Some(bytes.to_vec()));
    }
    Err((
        anyhow::anyhow!("too many redirects reading {}", redact_url(origin_url)),
        false,
    ))
}

fn auth_headers(auth: &ResolvedAuth) -> Result<HeaderMap> {
    let mut map = HeaderMap::new();
    match auth {
        ResolvedAuth::None => {}
        ResolvedAuth::Bearer(token) => {
            let val = HeaderValue::from_str(&format!("Bearer {token}"))
                .context("invalid Bearer token characters")?;
            map.insert(AUTHORIZATION, val);
        }
        ResolvedAuth::Headers(custom) => {
            for (k, v) in custom {
                let name = HeaderName::from_bytes(k.as_bytes())
                    .with_context(|| format!("invalid header name {k:?}"))?;
                let val = HeaderValue::from_str(v)
                    .with_context(|| format!("invalid header value for {k:?}"))?;
                map.insert(name, val);
            }
        }
    }
    Ok(map)
}

/// Minimal, strict TOML parser for `credentials.toml`.
/// Supports `[ "https://..." ]` table headers, `token = "..."`,
/// `headers = { "K" = "V", ... }`, `credential_process = ["cmd", ...]`,
/// and ignores reserved future string keys (`refresh_token`, `expires_at`, `issuer`, `client_id`).
pub fn parse_credentials_toml(input: &str) -> Result<BTreeMap<String, CredentialEntry>> {
    let mut out = BTreeMap::new();
    let mut current_key: Option<String> = None;

    for (idx, raw_line) in input.lines().enumerate() {
        let line_no = idx + 1;
        let line = strip_comment(raw_line).trim();
        if line.is_empty() {
            continue;
        }
        if line.starts_with('[') && line.ends_with(']') {
            let inner = line[1..line.len() - 1].trim();
            let section = parse_toml_string_or_bare(inner)
                .with_context(|| format!("line {line_no}: invalid section header"))?;
            current_key = Some(section.clone());
            out.entry(section).or_insert_with(CredentialEntry::default);
            continue;
        }
        let Some((k, v)) = line.split_once('=') else {
            bail!("line {line_no}: expected key = value");
        };
        let key = parse_toml_string_or_bare(k.trim())
            .with_context(|| format!("line {line_no}: invalid key"))?;
        let val = v.trim();
        let section = current_key
            .as_ref()
            .with_context(|| format!("line {line_no}: key {key:?} outside any [url] section"))?;
        let entry = out.get_mut(section).unwrap();
        match key.as_str() {
            "token" => {
                entry.token = Some(
                    parse_toml_string(val)
                        .with_context(|| format!("line {line_no}: token must be a string"))?,
                );
            }
            "headers" => {
                entry.headers = parse_inline_table(val)
                    .with_context(|| format!("line {line_no}: invalid headers table"))?;
            }
            "credential_process" => {
                entry.credential_process = Some(
                    parse_string_array(val)
                        .with_context(|| format!("line {line_no}: invalid credential_process"))?,
                );
            }
            // Reserved for future FDL 2.x OAuth 2.0 / OIDC flows.
            "refresh_token" | "expires_at" | "issuer" | "client_id" => {}
            _ => {}
        }
    }
    Ok(out)
}

fn strip_comment(line: &str) -> &str {
    let mut in_double = false;
    let mut in_single = false;
    let mut escaped = false;
    for (i, c) in line.char_indices() {
        if escaped {
            escaped = false;
            continue;
        }
        match c {
            '\\' if in_double => escaped = true,
            '"' if !in_single => in_double = !in_double,
            '\'' if !in_double => in_single = !in_single,
            '#' if !in_double && !in_single => return &line[..i],
            _ => {}
        }
    }
    line
}

fn parse_toml_string_or_bare(s: &str) -> Result<String> {
    if s.starts_with('"') || s.starts_with('\'') {
        parse_toml_string(s)
    } else if !s.is_empty() {
        Ok(s.to_owned())
    } else {
        bail!("empty key")
    }
}

fn parse_toml_string(s: &str) -> Result<String> {
    let s = s.trim();
    if let Some(inner) = s.strip_prefix('\'').and_then(|r| r.strip_suffix('\'')) {
        return Ok(inner.to_owned());
    }
    if let Some(inner) = s.strip_prefix('"').and_then(|r| r.strip_suffix('"')) {
        let mut out = String::with_capacity(inner.len());
        let mut chars = inner.chars();
        while let Some(c) = chars.next() {
            if c == '\\' {
                match chars.next().context("unterminated escape")? {
                    '"' => out.push('"'),
                    '\\' => out.push('\\'),
                    'n' => out.push('\n'),
                    'r' => out.push('\r'),
                    't' => out.push('\t'),
                    other => bail!("unsupported escape \\{other}"),
                }
            } else {
                out.push(c);
            }
        }
        return Ok(out);
    }
    bail!("expected quoted string")
}

fn parse_inline_table(s: &str) -> Result<BTreeMap<String, String>> {
    let inner = s
        .trim()
        .strip_prefix('{')
        .and_then(|r| r.strip_suffix('}'))
        .context("expected { ... }")?
        .trim();
    let mut map = BTreeMap::new();
    if inner.is_empty() {
        return Ok(map);
    }
    for part in split_csv(inner)? {
        let (k, v) = part.split_once('=').context("expected key = value")?;
        let key = parse_toml_string_or_bare(k.trim())?;
        let val = parse_toml_string(v.trim())?;
        map.insert(key, val);
    }
    Ok(map)
}

fn parse_string_array(s: &str) -> Result<Vec<String>> {
    let inner = s
        .trim()
        .strip_prefix('[')
        .and_then(|r| r.strip_suffix(']'))
        .context("expected [ ... ]")?
        .trim();
    if inner.is_empty() {
        return Ok(Vec::new());
    }
    split_csv(inner)?
        .into_iter()
        .map(|item| parse_toml_string(&item))
        .collect()
}

fn split_csv(s: &str) -> Result<Vec<String>> {
    let mut items = Vec::new();
    let mut cur = String::new();
    let mut in_double = false;
    let mut in_single = false;
    let mut escaped = false;
    for c in s.chars() {
        if escaped {
            cur.push(c);
            escaped = false;
            continue;
        }
        match c {
            '\\' if in_double => {
                cur.push(c);
                escaped = true;
            }
            '"' if !in_single => {
                in_double = !in_double;
                cur.push(c);
            }
            '\'' if !in_double => {
                in_single = !in_single;
                cur.push(c);
            }
            ',' if !in_double && !in_single => {
                let trimmed = cur.trim();
                if !trimmed.is_empty() {
                    items.push(trimmed.to_owned());
                }
                cur.clear();
            }
            _ => cur.push(c),
        }
    }
    ensure!(!in_double && !in_single, "unterminated string");
    let trimmed = cur.trim();
    if !trimmed.is_empty() {
        items.push(trimmed.to_owned());
    }
    Ok(items)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn origin_and_path_boundary_matching() {
        let a = Url::parse("https://data.example.org/a").unwrap();
        let a_slash = Url::parse("https://data.example.org/a/").unwrap();
        let root = Url::parse("https://data.example.org/").unwrap();

        assert!(match_prefix(&Url::parse("https://data.example.org/a").unwrap(), &a).is_some());
        assert!(
            match_prefix(
                &Url::parse("https://data.example.org/a/datapackage.json").unwrap(),
                &a
            )
            .is_some()
        );
        assert!(
            match_prefix(
                &Url::parse("https://data.example.org/a/datapackage.json").unwrap(),
                &a_slash
            )
            .is_some()
        );
        // Must NOT match /ab when configured for /a!
        assert!(
            match_prefix(
                &Url::parse("https://data.example.org/ab/datapackage.json").unwrap(),
                &a
            )
            .is_none()
        );
        // Case-insensitive host & explicit default port match.
        assert!(
            match_prefix(&Url::parse("https://DATA.EXAMPLE.ORG:443/a/x").unwrap(), &a).is_some()
        );
        // Different scheme or port must not match.
        assert!(match_prefix(&Url::parse("http://data.example.org/a/x").unwrap(), &a).is_none());
        assert!(
            match_prefix(
                &Url::parse("https://data.example.org:8443/a/x").unwrap(),
                &a
            )
            .is_none()
        );
        // Longest path wins.
        assert!(
            match_prefix(&Url::parse("https://data.example.org/a/x").unwrap(), &a).unwrap()
                > match_prefix(&Url::parse("https://data.example.org/a/x").unwrap(), &root)
                    .unwrap()
        );
    }

    #[test]
    fn transport_safety_blocks_plain_http_except_localhost() {
        assert!(is_transport_safe(
            &Url::parse("https://data.example.org/a").unwrap()
        ));
        assert!(is_transport_safe(
            &Url::parse("http://localhost:8000/a").unwrap()
        ));
        assert!(is_transport_safe(
            &Url::parse("http://127.0.0.1:8000/a").unwrap()
        ));
        assert!(is_transport_safe(
            &Url::parse("http://[::1]:8000/a").unwrap()
        ));
        assert!(!is_transport_safe(
            &Url::parse("http://data.example.org/a").unwrap()
        ));
        assert!(!is_transport_safe(
            &Url::parse("http://localhost.evil.org/a").unwrap()
        ));
    }

    #[test]
    fn parses_credentials_toml() {
        let doc = r#"
# Enterprise credentials
["https://data.acme.internal/"]
token = "tok-1"
refresh_token = "future-field"

["https://cf.acme.internal/team"]
headers = { "CF-Access-Client-Id" = "id1", "CF-Access-Client-Secret" = "sec2" }

["https://sso.acme.internal/"]
credential_process = ["acme-auth", "print-token"]
"#;
        let map = parse_credentials_toml(doc).unwrap();
        assert_eq!(
            map["https://data.acme.internal/"].token.as_deref(),
            Some("tok-1")
        );
        assert_eq!(
            map["https://cf.acme.internal/team"].headers["CF-Access-Client-Id"],
            "id1"
        );
        assert_eq!(
            map["https://sso.acme.internal/"]
                .credential_process
                .as_deref(),
            Some(&["acme-auth".to_owned(), "print-token".to_owned()][..])
        );
    }

    #[tokio::test(flavor = "current_thread")]
    async fn strips_credentials_on_cross_host_redirect() -> Result<()> {
        use std::io::{BufRead, BufReader, Write};
        use std::net::TcpListener;

        let target = TcpListener::bind("127.0.0.1:0")?;
        let target_port = target.local_addr()?.port();
        let origin = TcpListener::bind("127.0.0.1:0")?;
        let origin_port = origin.local_addr()?.port();

        let t1 = std::thread::spawn(move || -> Result<String> {
            let (mut s, _) = origin.accept()?;
            let mut r = BufReader::new(&s);
            let mut hdr = String::new();
            while !hdr.ends_with("\r\n\r\n") {
                r.read_line(&mut hdr)?;
            }
            write!(
                s,
                "HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1:{target_port}/secret.json\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            )?;
            Ok(hdr)
        });
        let t2 = std::thread::spawn(move || -> Result<String> {
            let (mut s, _) = target.accept()?;
            let mut r = BufReader::new(&s);
            let mut hdr = String::new();
            while !hdr.ends_with("\r\n\r\n") {
                r.read_line(&mut hdr)?;
            }
            write!(
                s,
                "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{{}}"
            )?;
            Ok(hdr)
        });

        let url = Url::parse(&format!("http://127.0.0.1:{origin_port}/datapackage.json"))?;
        let prefix = Url::parse(&format!("http://127.0.0.1:{origin_port}/"))?;
        let body = get_with_auth(
            &url,
            &ResolvedAuth::Bearer("topsecret".into()),
            Some(&prefix),
        )
        .await?;
        assert_eq!(body.as_deref(), Some(&b"{}"[..]));

        let h1 = t1.join().unwrap()?.to_ascii_lowercase();
        let h2 = t2.join().unwrap()?.to_ascii_lowercase();
        assert!(h1.contains("authorization: bearer topsecret"), "{h1}");
        assert!(
            !h2.contains("authorization:"),
            "leaked auth on redirect: {h2}"
        );
        Ok(())
    }

    #[tokio::test(flavor = "current_thread")]
    async fn strips_credentials_on_same_host_redirect_outside_prefix() -> Result<()> {
        use std::io::{BufRead, BufReader, Write};
        use std::net::TcpListener;

        let server = TcpListener::bind("127.0.0.1:0")?;
        let port = server.local_addr()?.port();

        let t = std::thread::spawn(move || -> Result<(String, String)> {
            let read_req = |resp: &str| -> Result<String> {
                let (mut s, _) = server.accept()?;
                let mut r = BufReader::new(&s);
                let mut hdr = String::new();
                while !hdr.ends_with("\r\n\r\n") {
                    r.read_line(&mut hdr)?;
                }
                s.write_all(resp.as_bytes())?;
                Ok(hdr)
            };
            let h1 = read_req(
                "HTTP/1.1 302 Found\r\nLocation: /b/secret.json?sig=TOPSECRET\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
            )?;
            let h2 = read_req(
                "HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
            )?;
            Ok((h1, h2))
        });

        let url = Url::parse(&format!("http://127.0.0.1:{port}/a/datapackage.json"))?;
        let prefix = Url::parse(&format!("http://127.0.0.1:{port}/a"))?;
        let err = get_with_auth(
            &url,
            &ResolvedAuth::Bearer("secret-a".into()),
            Some(&prefix),
        )
        .await
        .unwrap_err();
        // Query string of signed redirect URL must be stripped from error.
        let msg = format!("{err:#}");
        assert!(!msg.contains("TOPSECRET"), "signed query leaked: {msg}");
        assert!(msg.contains("/b/secret.json"), "{msg}");
        assert!(err.downcast_ref::<HttpStatusError>().is_some());

        let (h1, h2) = t.join().unwrap()?;
        assert!(
            h1.to_ascii_lowercase()
                .contains("authorization: bearer secret-a"),
            "{h1}"
        );
        assert!(
            !h2.to_ascii_lowercase().contains("authorization:"),
            "leaked /a credentials to /b on same-host redirect: {h2}"
        );
        Ok(())
    }

    #[test]
    fn debug_redacts_secrets_and_key_rejects_encoded_traversal() {
        let mut headers = BTreeMap::new();
        headers.insert("X-Api-Key".into(), "super-secret-header".into());
        let entry = CredentialEntry {
            token: Some("super-secret-token".into()),
            headers: headers.clone(),
            credential_process: Some(vec!["helper".into(), "--secret".into()]),
        };
        let entry_dbg = format!("{entry:?}");
        assert!(!entry_dbg.contains("super-secret-token"), "{entry_dbg}");
        assert!(!entry_dbg.contains("super-secret-header"), "{entry_dbg}");
        assert!(!entry_dbg.contains("--secret"), "{entry_dbg}");

        let auth_b = format!("{:?}", ResolvedAuth::Bearer("bearer-secret".into()));
        assert!(!auth_b.contains("bearer-secret"), "{auth_b}");
        let auth_h = format!("{:?}", ResolvedAuth::Headers(headers));
        assert!(!auth_h.contains("super-secret-header"), "{auth_h}");

        for bad in [
            "%2e%2e/secret.json",
            "%2E%2E/secret.json",
            "a/%2e%2e/b",
            "a%2fb",
            "a%5cb",
            "a?sig=1",
            "a#frag",
        ] {
            assert!(check_url_key(bad).is_err(), "{bad} must be rejected");
        }
    }

    #[test]
    #[cfg(unix)]
    fn credential_process_caches_output_and_hides_stderr() -> Result<()> {
        let tmp = tempfile::tempdir()?;
        let counter = tmp.path().join("count");
        let ok_script = tmp.path().join("ok.sh");
        fs::write(
            &ok_script,
            format!("echo x >> '{}'\necho cached-tok\n", counter.display()),
        )?;
        let cmd = vec!["/bin/sh".to_owned(), ok_script.display().to_string()];
        assert_eq!(run_credential_process(&cmd)?, "cached-tok");
        assert_eq!(run_credential_process(&cmd)?, "cached-tok");
        // Executed only once across both calls!
        assert_eq!(fs::read_to_string(&counter)?.lines().count(), 1);

        let fail_script = tmp.path().join("fail.sh");
        fs::write(&fail_script, "echo sensitive-stderr-secret >&2\nexit 1\n")?;
        let fail_cmd = vec!["/bin/sh".to_owned(), fail_script.display().to_string()];
        let err = run_credential_process(&fail_cmd).unwrap_err();
        let msg = format!("{err:#}");
        assert!(
            !msg.contains("sensitive-stderr-secret"),
            "stderr leaked: {msg}"
        );
        Ok(())
    }
}
