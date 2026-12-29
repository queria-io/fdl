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
use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;
use url::Url;

const MAX_REDIRECTS: usize = 10;

/// Controls which environment variable tokens are eligible for a request.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Scope<'a> {
    /// Single-host `--from <URL>` command: `FDL_TOKEN` and `credentials.toml`.
    FromHost,
    /// Named dependency / definition: `FDL_DEP_<NAME>_TOKEN` and `credentials.toml` (`FDL_TOKEN` is never used).
    Dependency(&'a str),
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct CredentialEntry {
    pub token: Option<String>,
    pub headers: BTreeMap<String, String>,
    pub credential_process: Option<Vec<String>>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ResolvedAuth {
    None,
    Bearer(String),
    Headers(BTreeMap<String, String>),
}

/// Read an object at `<root_url><key>` (supporting `file://`, `https://`, `http://`).
/// Returns `Ok(None)` on 404 / NotFound.
pub async fn fetch(root_url: &str, key: &str, scope: Scope<'_>) -> Result<Option<Vec<u8>>> {
    check_key(key)?;
    if let Some(dir) = from_file_url(root_url) {
        return match fs::read(dir.join(key)) {
            Ok(data) => Ok(Some(data)),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(e) => Err(e).with_context(|| format!("cannot read {root_url}{key}")),
        };
    }
    let full = format!("{}{key}", root_url.trim_end_matches('/').to_owned() + "/");
    let url = Url::parse(&full).with_context(|| format!("invalid URL {full:?}"))?;
    let auth = resolve(&url, scope)?;
    get_with_auth(&url, &auth).await
}

/// Whether credentials are configured for `root_url` under `scope` (without executing
/// `credential_process` or returning raw secrets).
pub fn has_credentials(root_url: &str, scope: Scope<'_>) -> bool {
    let Ok(url) = Url::parse(root_url) else {
        return false;
    };
    if !is_transport_safe(&url) {
        return false;
    }
    match scope {
        Scope::Dependency(name) => {
            let var = format!("FDL_DEP_{}_TOKEN", name.to_uppercase());
            if non_empty_env(&var).is_some() {
                return true;
            }
        }
        Scope::FromHost => {
            if non_empty_env("FDL_TOKEN").is_some() {
                return true;
            }
        }
    }
    load_credentials_file()
        .ok()
        .flatten()
        .and_then(|entries| match_entry(&url, &entries).cloned())
        .is_some()
}

/// Resolve credentials for `url` under `scope` according to FDL 2.0 precedence
/// and transport security rules.
pub fn resolve(url: &Url, scope: Scope<'_>) -> Result<ResolvedAuth> {
    if !matches!(url.scheme(), "https" | "http") {
        return Ok(ResolvedAuth::None);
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
            return Ok(ResolvedAuth::None);
        }
        return Ok(ResolvedAuth::Bearer(token));
    }
    let Some(entries) = load_credentials_file()? else {
        return Ok(ResolvedAuth::None);
    };
    let Some(entry) = match_entry(url, &entries) else {
        return Ok(ResolvedAuth::None);
    };
    if !is_transport_safe(url) {
        return Ok(ResolvedAuth::None);
    }
    if let Some(token) = &entry.token {
        return Ok(ResolvedAuth::Bearer(token.clone()));
    }
    if !entry.headers.is_empty() {
        return Ok(ResolvedAuth::Headers(entry.headers.clone()));
    }
    if let Some(cmd) = &entry.credential_process {
        let token = run_credential_process(cmd)?;
        return Ok(ResolvedAuth::Bearer(token));
    }
    Ok(ResolvedAuth::None)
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
    entries
        .iter()
        .filter_map(|(prefix_str, entry)| {
            let prefix = Url::parse(prefix_str).ok()?;
            let score = match_prefix(target, &prefix)?;
            Some((score, entry))
        })
        .max_by_key(|(score, _)| *score)
        .map(|(_, entry)| entry)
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
    let output = Command::new(&cmd[0])
        .args(&cmd[1..])
        .output()
        .with_context(|| format!("failed to run credential_process {:?}", cmd[0]))?;
    ensure!(
        output.status.success(),
        "credential_process {:?} exited with {}: {}",
        cmd[0],
        output.status,
        String::from_utf8_lossy(&output.stderr).trim()
    );
    let token = String::from_utf8(output.stdout)
        .context("credential_process output is not UTF-8")?
        .trim()
        .to_owned();
    ensure!(
        !token.is_empty(),
        "credential_process returned an empty token"
    );
    Ok(token)
}

async fn get_with_auth(origin_url: &Url, auth: &ResolvedAuth) -> Result<Option<Vec<u8>>> {
    let client = Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .build()?;
    let mut attempt = 0usize;
    loop {
        match get_once(&client, origin_url, auth).await {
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
) -> std::result::Result<Option<Vec<u8>>, (anyhow::Error, bool)> {
    let mut current = origin_url.clone();
    for _ in 0..=MAX_REDIRECTS {
        let mut req = client.get(current.clone());
        // Only attach credentials on the exact origin and safe transport.
        if same_origin(&current, origin_url) && is_transport_safe(&current) {
            let headers = auth_headers(auth).map_err(|e| (e, false))?;
            req = req.headers(headers);
        }
        let resp = req.send().await.map_err(|e| {
            (
                anyhow::Error::new(e).context(format!("cannot read {current}")),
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
                        anyhow::anyhow!("redirect from {current} without Location header"),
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
            return Err((anyhow::anyhow!("HTTP {status} reading {current}"), true));
        }
        if !status.is_success() {
            return Err((anyhow::anyhow!("HTTP {status} reading {current}"), false));
        }
        let bytes = resp.bytes().await.map_err(|e| {
            (
                anyhow::Error::new(e).context(format!("cannot read {current}")),
                true,
            )
        })?;
        return Ok(Some(bytes.to_vec()));
    }
    Err((
        anyhow::anyhow!("too many redirects reading {origin_url}"),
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
        let body = get_with_auth(&url, &ResolvedAuth::Bearer("topsecret".into())).await?;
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
}
