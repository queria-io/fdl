"""Unit tests for FDL foundation modules (disk, semver, store, http_auth, project, host)."""

from __future__ import annotations

import http.server
import json
import os
from pathlib import Path
import threading
import uuid

import pytest

from fdl import disk, host, http_auth, project, semver, store
from fdl.errors import FdlError, HttpStatusError
from fdl.uuidv7 import now_v7


def test_disk_inside_and_file_urls(tmp_path: Path) -> None:
    assert disk.inside("tables/main/t/a.parquet")
    for bad in ["/etc/passwd", "../a", "a/../../b", "s3://bucket/a"]:
        assert not disk.inside(bad)
    d = tmp_path / "my dataset"
    d.mkdir()
    url = disk.to_file_url(tmp_path, "my dataset")
    resolved = disk.from_file_url(url)
    assert resolved is not None
    assert resolved.resolve() == d.resolve()
    assert disk.from_file_url("https://example.org/data/") is None


def test_uuidv7_monotonic() -> None:
    ids = [now_v7() for _ in range(100)]
    assert len(set(ids)) == 100
    assert all(u.version == 7 for u in ids)
    assert [str(u) for u in ids] == sorted(str(u) for u in ids)


def test_semver_ordering_and_ranges() -> None:
    v1 = semver.Version.parse("1.0.0")
    v1_1 = semver.Version.parse("1.1.0")
    v2 = semver.Version.parse("2.0.0")
    v1_pre = semver.Version.parse("1.0.0-alpha.1")
    assert v1_pre < v1 < v1_1 < v2

    req = semver.VersionReq.parse("^1.0.0")
    assert req.matches(v1)
    assert req.matches(v1_1)
    assert not req.matches(v2)
    assert not req.matches(v1_pre)

    req_tilde = semver.VersionReq.parse("~1.0.0")
    assert req_tilde.matches(semver.Version.parse("1.0.5"))
    assert not req_tilde.matches(v1_1)


def test_store_keys_and_local_lock(tmp_path: Path) -> None:
    assert store.s3_location("bucket/a/b/") == ("bucket", "a/b/")
    assert store.s3_location("bucket") == ("bucket", "")
    for bad in ["/prefix", "user@bucket/key", "bucket/../x", "bucket/a?x", "bucket/a//b"]:
        with pytest.raises(FdlError):
            store.s3_location(bad)
    for bad in ["", "/absolute", "../outside", "a/../b", "https://example.org/path"]:
        with pytest.raises(FdlError):
            store.check_key(bad)

    st = store.Store.open(tmp_path, "site")
    assert isinstance(st, store.LocalStore)

    def _work() -> int:
        assert (tmp_path / "site" / store.WRITER).exists()
        assert st.create("datapackage.json", b"{}")
        assert not st.create("datapackage.json", b"{}")
        return 42

    assert st.exclusive(_work) == 42
    assert not (tmp_path / "site" / store.WRITER).exists()


def test_http_auth_matching_and_redaction(tmp_path: Path) -> None:
    a = "https://data.example.org/a"
    root = "https://data.example.org/"
    assert http_auth.match_prefix("https://data.example.org/a/datapackage.json", a) is not None
    assert http_auth.match_prefix("https://data.example.org/ab/datapackage.json", a) is None
    assert http_auth.match_prefix("https://DATA.EXAMPLE.ORG:443/a/x", a) is not None
    assert http_auth.match_prefix("http://data.example.org/a/x", a) is None
    assert http_auth.match_prefix("https://data.example.org/a/x", a) > http_auth.match_prefix(
        "https://data.example.org/a/x", root
    )

    assert http_auth.is_transport_safe("https://data.example.org/a")
    assert http_auth.is_transport_safe("http://localhost:8000/a")
    assert http_auth.is_transport_safe("http://127.0.0.1:8000/a")
    assert not http_auth.is_transport_safe("http://data.example.org/a")
    assert not http_auth.is_transport_safe("http://localhost.evil.org/a")

    for bad in ["%2e%2e/secret.json", "%2E%2E/secret.json", "a/%2e%2e/b", "a%2fb", "a?sig=1"]:
        with pytest.raises(FdlError):
            http_auth.check_url_key(bad)

    doc = '''
["https://data.acme.internal/"]
token = "tok-1"
refresh_token = "future"

["https://cf.acme.internal/team"]
headers = { "CF-Access-Client-Id" = "id1" }
'''
    parsed = http_auth.parse_credentials_toml(doc)
    assert parsed["https://data.acme.internal/"].token == "tok-1"
    assert "tok-1" not in repr(parsed["https://data.acme.internal/"])


def test_http_auth_strips_credentials_on_redirect() -> None:
    seen: list[dict[str, str]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append({k.lower(): v for k, v in self.headers.items()})
            if self.path.startswith("/a/"):
                self.send_response(302)
                self.send_header("Location", "/b/secret.json?sig=TOPSECRET")
                self.end_headers()
            else:
                self.send_response(403)
                self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with pytest.raises(HttpStatusError) as exc_info:
            http_auth.get_with_auth(
                f"http://127.0.0.1:{port}/a/datapackage.json",
                http_auth.ResolvedAuth("bearer", token="secret-a"),
                f"http://127.0.0.1:{port}/a",
            )
        assert "TOPSECRET" not in str(exc_info.value)
        assert "/b/secret.json" in str(exc_info.value)
        assert seen[0].get("authorization") == "Bearer secret-a"
        assert "authorization" not in seen[1]
    finally:
        srv.shutdown()
        srv.server_close()


def test_project_init_and_host_add(tmp_path: Path) -> None:
    project.init_project(tmp_path, name="my-dataset")
    proj = project.Project.open(tmp_path)
    src = proj.source()
    assert src["name"] == "my-dataset"
    assert uuid.UUID(src["id"]).version == 7
    url = host.add_host(proj, "default", None, "site")
    assert url == "http://localhost:8000/"
    assert host.list_hosts(proj) == [("default", "http://localhost:8000/", "site")]
    assert "site/" in (tmp_path / ".gitignore").read_text()
