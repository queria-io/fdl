"""HTTP authentication for reading private and enterprise FDL hosts.

Enforces strict credential scoping:
1. FDL_DEP_<NAME>_TOKEN (only for the named dependency)
2. FDL_TOKEN (only for --from <URL>, never for dependencies)
3. ~/.config/fdl/credentials.toml (or FDL_CREDENTIALS_FILE), matched by
   exact origin (scheme, case-insensitive host, effective port) and '/'
   path-segment boundary (longest matching path wins).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from dataclasses import dataclass, field
import os
import re
from pathlib import Path
import stat
import subprocess
import threading
import time
import tomllib
from urllib.parse import urljoin, urlparse, urlunparse

from fdl.disk import from_file_url
from fdl.errors import FdlError, HttpStatusError
from fdl.store import RETRIES, check_key, note_retry

if TYPE_CHECKING:
    import httpx


MAX_REDIRECTS = 10

_PROCESS_CACHE_LOCK = threading.Lock()
_PROCESS_CACHE: dict[tuple[str, ...], str] = {}


def redact_url(url: str) -> str:
    """Strip query string, fragment, and userinfo from a URL."""
    parsed = urlparse(url)
    netloc = parsed.hostname or ""
    if ":" in netloc and not netloc.startswith("["):
        netloc = f"[{netloc}]"
    if parsed.port is not None:
        netloc = f"{netloc}:{parsed.port}"
    return urlunparse((parsed.scheme, netloc, parsed.path, "", "", ""))


@dataclass(frozen=True)
class Scope:
    """Controls which environment variable tokens are eligible for a request."""

    kind: str  # "from_host" | "dependency"
    name: str | None = None

    @staticmethod
    def from_host() -> Scope:
        return Scope("from_host", None)

    @staticmethod
    def dependency(name: str) -> Scope:
        return Scope("dependency", name)


@dataclass
class CredentialEntry:
    token: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    credential_process: list[str] | None = None

    def __repr__(self) -> str:
        hdrs = {k: "[REDACTED]" for k in self.headers}
        proc = self.credential_process[0] if self.credential_process else None
        return (
            f"CredentialEntry(token={'[REDACTED]' if self.token else None}, "
            f"headers={hdrs}, credential_process={proc!r})"
        )


@dataclass
class ResolvedAuth:
    kind: str = "none"  # "none" | "bearer" | "headers"
    token: str | None = None
    headers: dict[str, str] = field(default_factory=dict)

    def __repr__(self) -> str:
        if self.kind == "none":
            return "ResolvedAuth(none)"
        if self.kind == "bearer":
            return "ResolvedAuth(bearer=[REDACTED])"
        return f"ResolvedAuth(headers={{{', '.join(f'{k!r}: [REDACTED]' for k in self.headers)}}})"


def check_url_key(key: str) -> None:
    """Reject percent-encoded traversal, queries, fragments, or control characters."""
    check_key(key)
    if any(c in "?#" or ord(c) < 32 or ord(c) == 127 for c in key):
        raise FdlError(
            f"invalid path {key!r}: must not contain query, fragment, or control characters"
        )
    lower = key.lower()
    for forbidden in ("%2e", "%2f", "%5c"):
        if forbidden in lower:
            raise FdlError(f"invalid path {key!r}: encoded path traversal is not allowed")


def _effective_port(parsed) -> int | None:
    if parsed.port is not None:
        return parsed.port
    if parsed.scheme == "https":
        return 443
    if parsed.scheme == "http":
        return 80
    return None


def is_transport_safe(url: str) -> bool:
    """Plain http:// is permitted ONLY for localhost (127.0.0.1 / [::1])."""
    parsed = urlparse(url)
    if parsed.scheme == "https":
        return True
    if parsed.scheme == "http":
        host = (parsed.hostname or "").lower()
        return host in ("localhost", "127.0.0.1", "::1")
    return False


def same_origin(a: str, b: str) -> bool:
    pa, pb = urlparse(a), urlparse(b)
    return (
        pa.scheme == pb.scheme
        and (pa.hostname or "").lower() == (pb.hostname or "").lower()
        and _effective_port(pa) == _effective_port(pb)
    )


def has_dot_segments(path: str) -> bool:
    """Whether a URL path has `.` or `..` segments, which the HTTP client or a server resolves."""
    decoded = re.sub("%2e", ".", path, flags=re.IGNORECASE).replace("\\", "/")
    return any(segment in (".", "..") for segment in decoded.split("/"))


def validate_url(url: str, at: str) -> str:
    """Validate and normalize an upstream dataset root URL."""
    trimmed = url.rstrip("/")
    if "://" not in trimmed:
        raise FdlError(f"{at}: the URL must start with https://, http:// or file://")
    scheme, rest = trimmed.split("://", 1)
    if scheme not in ("https", "http", "file") or not rest:
        raise FdlError(f"{at}: the URL must start with https://, http:// or file://")
    authority = rest.split("/", 1)[0]
    if (
        any(c in "?#" or c.isspace() or ord(c) < 32 or ord(c) == 127 for c in rest)
        or "@" in authority
    ):
        raise FdlError(
            f"{at}: the URL must not include a user, a query, a fragment or spaces"
        )
    if has_dot_segments(rest):
        raise FdlError(f"{at}: the URL must not include '.' or '..' path segments")
    try:
        parts = urlparse(trimmed)
        if "\\" in rest or re.search(r"%(2f|5c)", rest, re.I):
            raise ValueError
        if scheme == "file":
            if parts.netloc or not parts.path.startswith("/"):
                raise ValueError
        elif not parts.hostname or parts.port == 0:
            raise ValueError
    except ValueError as exc:
        raise FdlError(f"{at}: invalid dataset URL") from exc
    return f"{trimmed}/"


def match_prefix(target: str, prefix: str) -> int | None:
    """Match target against prefix on exact origin and '/' path-segment boundary.

    A path with dot segments matches nothing: the request would go to another path.
    """
    if not same_origin(target, prefix):
        return None
    pt, pp = urlparse(target), urlparse(prefix)
    if has_dot_segments(pt.path) or has_dot_segments(pp.path):
        return None
    norm = pp.path.rstrip("/")
    if not norm:
        return 1
    tpath = pt.path
    if tpath == norm or tpath.startswith(f"{norm}/"):
        return len(norm) + 1
    return None


def _match_entry_with_prefix(
    target: str, entries: dict[str, CredentialEntry]
) -> tuple[str, CredentialEntry] | None:
    best: tuple[int, str, CredentialEntry] | None = None
    for prefix_str, entry in entries.items():
        score = match_prefix(target, prefix_str)
        if score is not None and (best is None or score > best[0]):
            best = (score, prefix_str, entry)
    return (best[1], best[2]) if best else None


def _non_empty_env(name: str) -> str | None:
    val = os.environ.get(name, "")
    return val if val else None


def _credentials_path() -> Path | None:
    custom = _non_empty_env("FDL_CREDENTIALS_FILE")
    if custom:
        return Path(custom)
    home = _non_empty_env("HOME") or _non_empty_env("USERPROFILE")
    if not home:
        return None
    return Path(home) / ".config" / "fdl" / "credentials.toml"


def _check_permissions(path: Path) -> None:
    if os.name != "posix":
        return
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        raise FdlError(
            f"credentials file {path} is readable by group or others "
            f"(mode {mode:o}); run `chmod 600 {path}`"
        )


def parse_credentials_toml(text: str) -> dict[str, CredentialEntry]:
    """Parse credentials.toml into URL-prefix -> CredentialEntry mapping."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise FdlError(f"invalid credentials TOML: {exc}") from exc
    out: dict[str, CredentialEntry] = {}
    for section, body in raw.items():
        if not isinstance(body, dict):
            raise FdlError(f"expected table for [{section}]")
        entry = CredentialEntry()
        if "token" in body:
            if not isinstance(body["token"], str):
                raise FdlError(f"[{section}].token must be a string")
            entry.token = body["token"]
        if "headers" in body:
            if not isinstance(body["headers"], dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in body["headers"].items()
            ):
                raise FdlError(f"[{section}].headers must be a table of strings")
            entry.headers = dict(body["headers"])
        if "credential_process" in body:
            proc = body["credential_process"]
            if not isinstance(proc, list) or not all(isinstance(x, str) for x in proc):
                raise FdlError(f"[{section}].credential_process must be a list of strings")
            entry.credential_process = list(proc)
        out[section] = entry
    return out


def _load_credentials_file() -> dict[str, CredentialEntry] | None:
    path = _credentials_path()
    if path is None or not path.is_file():
        return None
    _check_permissions(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise FdlError(f"cannot read credentials file {path}: {exc}") from exc
    return parse_credentials_toml(text)


def run_credential_process(cmd: list[str]) -> str:
    """Run an external credential helper and cache its stdout token per process."""
    if not cmd:
        raise FdlError("credential_process must not be empty")
    key = tuple(cmd)
    with _PROCESS_CACHE_LOCK:
        if key in _PROCESS_CACHE:
            return _PROCESS_CACHE[key]
    try:
        out = subprocess.run(cmd, capture_output=True, check=False)
    except OSError as exc:
        raise FdlError(f"failed to run credential_process {cmd[0]!r}: {exc}") from exc
    if out.returncode != 0:
        # Never leak stderr from credential helpers.
        raise FdlError(f"credential_process {cmd[0]!r} exited with {out.returncode}")
    try:
        token = out.stdout.decode("utf-8").strip()
    except UnicodeDecodeError as exc:
        raise FdlError("credential_process output is not UTF-8") from exc
    if not token:
        raise FdlError("credential_process returned an empty token")
    with _PROCESS_CACHE_LOCK:
        _PROCESS_CACHE[key] = token
    return token


def _resolve_with_prefix(url: str, root: str, scope: Scope, *, allow_env: bool = True) -> tuple[ResolvedAuth, str | None]:
    scheme = urlparse(url).scheme
    if scheme not in ("https", "http"):
        return ResolvedAuth(), None
    env_token = (
        _non_empty_env(f"FDL_DEP_{scope.name.upper()}_TOKEN")
        if scope.kind == "dependency" and scope.name
        else _non_empty_env("FDL_TOKEN")
    )
    if allow_env and env_token:
        if not is_transport_safe(url):
            return ResolvedAuth(), None
        return ResolvedAuth("bearer", token=env_token), root
    entries = _load_credentials_file()
    if not entries:
        return ResolvedAuth(), None
    matched = _match_entry_with_prefix(url, entries)
    if matched is None or not is_transport_safe(url):
        return ResolvedAuth(), None
    matched_prefix, entry = matched
    if entry.token is not None:
        return ResolvedAuth("bearer", token=entry.token), matched_prefix
    if entry.headers:
        return ResolvedAuth("headers", headers=dict(entry.headers)), matched_prefix
    if entry.credential_process is not None:
        tok = run_credential_process(entry.credential_process)
        return ResolvedAuth("bearer", token=tok), matched_prefix
    return ResolvedAuth(), None


def _auth_headers(auth: ResolvedAuth) -> dict[str, str]:
    if auth.kind == "bearer" and auth.token is not None:
        return {"Authorization": f"Bearer {auth.token}"}
    if auth.kind == "headers":
        return dict(auth.headers)
    return {}


def has_input_credentials(root: str, name: str) -> bool:
    """Choose the scoped reader even for credentials limited to a subdirectory."""
    if not is_transport_safe(root):
        return False
    if _non_empty_env(f"FDL_DEP_{name.upper()}_TOKEN"):
        return True
    return any(
        match_prefix(root, prefix) is not None or match_prefix(prefix, root) is not None
        for prefix in _load_credentials_file() or {}
    )


def request_headers(root: str, key: str, scope: Scope | None = None) -> dict[str, str]:
    """Resolve credentials for a single request that must not follow redirects."""
    check_url_key(key)
    url = root + key
    if match_prefix(url, root) is None:
        raise FdlError("path outside dataset")
    auth, prefix = _resolve_with_prefix(url, root, scope or Scope.from_host())
    if not prefix or match_prefix(url, prefix) is None or not is_transport_safe(url):
        return {}
    return _auth_headers(auth)


def get_with_auth(
    origin_url: str, auth: ResolvedAuth, allowed_prefix: str | None
) -> bytes | None:
    """GET origin_url with scoped auth, manual redirect handling, and retries."""
    import httpx

    attempt = 0
    with httpx.Client(follow_redirects=False, timeout=60.0) as client:
        while True:
            try:
                return _get_once(client, origin_url, auth, allowed_prefix)
            except _RetryableError as exc:
                if attempt < RETRIES:
                    wait = float(1 << attempt)
                    note_retry(wait, exc.cause)
                    time.sleep(wait)
                    attempt += 1
                    continue
                raise exc.cause from exc


class _RetryableError(Exception):
    def __init__(self, cause: Exception) -> None:
        self.cause = cause


def _get_once(
    client: httpx.Client,
    origin_url: str,
    auth: ResolvedAuth,
    allowed_prefix: str | None,
) -> bytes | None:
    import httpx

    current = origin_url
    for _ in range(MAX_REDIRECTS + 1):
        headers: dict[str, str] = {}
        path_allowed = allowed_prefix is not None and match_prefix(current, allowed_prefix) is not None
        if same_origin(current, origin_url) and is_transport_safe(current) and path_allowed:
            headers = _auth_headers(auth)
        try:
            resp = client.get(current, headers=headers)
        except httpx.HTTPError as exc:
            raise _RetryableError(FdlError(f"cannot read {redact_url(current)}: {exc.__class__.__name__}")) from exc
        status = resp.status_code
        if status in (301, 302, 303, 307, 308):
            loc = resp.headers.get("location")
            if not loc:
                raise FdlError(f"redirect from {redact_url(current)} without Location header")
            # A redirect must not forward a session cookie to another port or path.
            client.cookies.clear()
            current = urljoin(current, loc)
            continue
        if status == 404:
            return None
        if status >= 500 or status == 429:
            raise _RetryableError(HttpStatusError(status, redact_url(current)))
        if not (200 <= status < 300):
            raise HttpStatusError(status, redact_url(current))
        return resp.content
    raise FdlError(f"too many redirects reading {redact_url(origin_url)}")


def fetch(root_url: str, key: str, scope: Scope) -> bytes | None:
    """Read an object at `<root_url><key>` (file://, http://, https://). None on 404."""
    check_url_key(key)
    local_dir = from_file_url(root_url)
    if local_dir is not None:
        target = local_dir / key
        if not target.is_file():
            return None
        try:
            return target.read_bytes()
        except OSError as exc:
            raise FdlError(f"cannot read {root_url}{key}: {exc}") from exc
    normalized_root = root_url.rstrip("/") + "/"
    full = normalized_root + key
    if match_prefix(full, normalized_root) is None:
        raise FdlError(f"path {key!r} escapes dataset root {redact_url(normalized_root)}")
    auth, allowed_prefix = _resolve_with_prefix(full, normalized_root, scope)
    if scope.kind == "dependency" and allowed_prefix and match_prefix(normalized_root, allowed_prefix) is not None:
        allowed_prefix = normalized_root
    return get_with_auth(full, auth, allowed_prefix)
