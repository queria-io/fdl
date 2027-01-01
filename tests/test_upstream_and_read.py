"""Comprehensive tests for versions, releases, serve, read, export, and upstream modules."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import threading
from typing import Any

import httpx
import pytest

from fdl import export, host, http_auth, manifest, project, read, releases, serve, store, upstream, versions
from fdl.disk import sha256_bytes, write_json
from fdl.errors import FdlError
from fdl.http_auth import AuthKind
from fdl.semver import Version, VersionReq
from fdl.uuidv7 import now_v7


def _make_published_site(
    site_dir: Path,
    *,
    dataset_name: str = "shop",
    ds_id: str | None = None,
    version_specs: list[dict[str, Any]] | None = None,
    with_rest: bool = True,
) -> tuple[str, list[dict[str, Any]]]:
    """Create a realistic published FDL v2 site directory on disk."""
    site_dir.mkdir(parents=True, exist_ok=True)
    ds_uuid = ds_id or str(now_v7())
    specs = version_specs or [{"version": "1.0.0", "message": "Initial release"}]
    resources: list[dict[str, Any]] = []
    latest_active_commit: str | None = None

    for spec in specs:
        commit_id = spec.get("commit") or str(now_v7())
        ver = spec["version"]
        tables = spec.get(
            "tables",
            [
                {
                    "name": "main.orders",
                    "type": "table",
                    "format": "parquet",
                    "mediatype": "application/vnd.apache.parquet",
                    "schema": {"fields": [{"name": "id", "type": "integer"}]},
                }
            ],
        )
        doc_resources: list[dict[str, Any]] = []
        for doc in spec.get("documents", []):
            doc_bytes: bytes = doc["bytes"]
            digest = sha256_bytes(doc_bytes)
            rel = f"assets/{digest}"
            dest = site_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(doc_bytes)
            doc_resources.append(
                {
                    "name": doc["name"],
                    "path": rel,
                    "bytes": len(doc_bytes),
                    "hash": f"sha256:{digest}",
                    "mediatype": doc.get("mediatype", "text/markdown"),
                }
            )

        manifest_obj: dict[str, Any] = {
            "$schema": manifest.MANIFEST_SCHEMA,
            "id": ds_uuid,
            "name": dataset_name,
            "fdl:commit": commit_id,
            "created": "2026-12-30T00:00:00Z",
            "resources": [*tables, *doc_resources],
        }
        if "entities" in spec:
            manifest_obj[manifest.ENTITIES] = spec["entities"]

        manifest_path = manifest.manifest_name(commit_id)
        manifest_bytes = (json.dumps(manifest_obj, indent=2) + "\n").encode("utf-8")
        (site_dir / manifest_path).write_bytes(manifest_bytes)
        manifest_hash = f"sha256:{sha256_bytes(manifest_bytes)}"

        entry: dict[str, Any] = {
            "name": f"{dataset_name}-{ver}",
            "fdl:version": ver,
            "fdl:commit": commit_id,
            "fdl:published": spec.get("published", "2026-12-30T00:00:00Z"),
            "fdl:author": {"name": spec.get("author", "Alice")},
            "path": manifest_path,
            "hash": manifest_hash,
        }
        if "message" in spec:
            entry["fdl:message"] = spec["message"]
        if "catalog" in spec:
            entry["fdl:catalog"] = spec["catalog"]
        elif with_rest:
            entry["fdl:catalog"] = f"catalog/{commit_id}/"
        if "withdrawn" in spec:
            entry[manifest.WITHDRAWN] = spec["withdrawn"]
            entry.pop("fdl:catalog", None)
            entry.pop("hash", None)
        if "expired" in spec:
            entry[manifest.EXPIRED] = spec["expired"]
            entry.pop("fdl:catalog", None)
            entry.pop("hash", None)
        else:
            if "withdrawn" not in spec:
                latest_active_commit = commit_id

        resources.append(entry)

        if with_rest and "withdrawn" not in spec and "expired" not in spec:
            cfg = {"defaults": {}, "overrides": {}, "endpoints": []}
            for p in (
                site_dir / "rest" / commit_id / "v1" / "config",
                site_dir / "rest" / commit_id / "v1" / "namespaces" / "index.html",
                site_dir / "rest" / "v1" / commit_id / "namespaces" / "index.html",
            ):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps(cfg), encoding="utf-8")

    if with_rest and latest_active_commit is not None:
        latest_cfg = site_dir / "rest" / "v1" / "config"
        latest_cfg.parent.mkdir(parents=True, exist_ok=True)
        latest_cfg.write_text(
            json.dumps({"defaults": {}, "overrides": {"prefix": latest_active_commit}, "endpoints": []}),
            encoding="utf-8",
        )

    catalog_doc = {
        "$schema": manifest.CATALOG_SCHEMA,
        "profile": "data-package-catalog",
        "id": ds_uuid,
        "name": dataset_name,
        "resources": resources,
    }
    write_json(site_dir / "datapackage.json", catalog_doc)
    return ds_uuid, resources


def _start_local_server(site_dir: Path, path_prefix: str = "/") -> tuple[str, threading.Event, threading.Thread]:
    """Start `fdl.serve` on an ephemeral localhost port and return `(base_url, stop_event, thread)`."""
    st = store.LocalStore(site_dir)
    # Bind port 0 via create_server to get an ephemeral port without race conditions.
    tmp_host = host.Host(name="local", url=f"http://127.0.0.1:0{path_prefix}", store=st)
    srv = serve.create_server(tmp_host)
    port = srv.server_address[1]
    base_url = f"http://127.0.0.1:{port}{path_prefix}"
    stop_event = threading.Event()

    def _run() -> None:
        try:
            srv.serve_forever(poll_interval=0.05)
        finally:
            srv.server_close()

    def _watch() -> None:
        stop_event.wait()
        srv.shutdown()

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    threading.Thread(target=_watch, daemon=True).start()
    return base_url, stop_event, t


# ---------------------------------------------------------------------------
# versions.py tests
# ---------------------------------------------------------------------------


def test_versions_next_bump_and_find() -> None:
    def _entry(num: str, commit: str | None = None, **extra: Any) -> dict[str, Any]:
        return {
            "fdl:version": num,
            "fdl:commit": commit or num,
            "path": "p",
            "hash": "h",
            **extra,
        }

    list_obj = {
        "resources": [
            _entry("1.9.3"),
            _entry("1.10.1"),
            _entry("1.2.0"),
        ]
    }
    listed = versions.Listed.read(list_obj)
    assert [str(v) for v in versions.next_versions(listed)] == ["1.10.2", "1.11.0", "2.0.0"]
    assert [str(v) for v in versions.next_versions([])] == ["1.0.0", "0.1.0"]

    list_obj2 = {
        "resources": [
            _entry("1.9.0", "a"),
            _entry("1.10.0", "b"),
            _entry("1.2.0", "c"),
            {"fdl:version": "2.0.0", "fdl:commit": "d", "path": "p", manifest.WITHDRAWN: "bad"},
            {
                "fdl:version": "2.1.0",
                "fdl:commit": "e",
                "path": "p",
                manifest.EXPIRED: "2026-12-29T00:00:00Z",
            },
        ]
    }
    vs = versions.Listed.read(list_obj2)
    for name, expected in (("latest", "b"), ("1.9.0", "a"), ("c", "c")):
        assert versions.Listed.find(vs, name).commit == expected
    assert versions.latest_commit(list_obj2) == "b"

    for bad in ("1.9", "2.0.0", "2.1.0"):
        with pytest.raises(FdlError):
            versions.Listed.find(vs, bad)


def test_versions_verified_and_retry_conflicts() -> None:
    commit_id = str(now_v7())
    payload = json.dumps(
        {
            "$schema": manifest.MANIFEST_SCHEMA,
            "id": str(now_v7()),
            "name": "ds",
            "fdl:commit": commit_id,
            "resources": [],
        }
    ).encode("utf-8")
    digest = f"sha256:{sha256_bytes(payload)}"
    entry = versions.Listed(
        position=0,
        number=Version(1, 0, 0),
        commit=commit_id,
        withdrawn=None,
        expired=None,
        expiring=False,
        path=manifest.manifest_name(commit_id),
        hash=digest,
    )
    assert entry.verified(payload)["fdl:commit"] == commit_id

    with pytest.raises(FdlError, match="SHA-256 mismatch"):
        entry.verified(payload + b" ")

    wrong_commit = versions.Listed(
        position=0,
        number=Version(1, 0, 0),
        commit=str(now_v7()),
        withdrawn=None,
        expired=None,
        expiring=False,
        path=entry.path,
        hash=digest,
    )
    with pytest.raises(FdlError, match="commit mismatch"):
        wrong_commit.verified(payload)

    attempts = 0

    def _always_conflict() -> None:
        nonlocal attempts
        attempts += 1
        return None

    with pytest.raises(FdlError, match="conditional write conflict"):
        versions.retry_conflicts(_always_conflict)
    assert attempts == versions.MAX_RETRIES + 1

    attempts = 0

    def _immediate_error() -> None:
        nonlocal attempts
        attempts += 1
        raise FdlError("unsupported")

    with pytest.raises(FdlError, match="unsupported"):
        versions.retry_conflicts(_immediate_error)
    assert attempts == 1


def test_versions_check_expired() -> None:
    v_expiring = versions.Listed(
        position=0,
        number=Version(1, 0, 0),
        commit="c1",
        withdrawn=None,
        expired=None,
        expiring=True,
        path="p",
        hash="h",
    )
    with pytest.raises(FdlError, match="is being deleted"):
        versions.check_expired([v_expiring], None)

    v_expired = versions.Listed(
        position=0,
        number=Version(1, 0, 0),
        commit="c1",
        withdrawn=None,
        expired="2026-12-30T00:00:00Z",
        expiring=False,
        path="p",
        hash=None,
    )
    versions.check_expired([v_expired], "c2")
    with pytest.raises(FdlError, match="was deleted at"):
        versions.check_expired([v_expired], "c1")


# ---------------------------------------------------------------------------
# releases.py tests
# ---------------------------------------------------------------------------


def test_releases_record_check_current_and_repair(tmp_path: Path) -> None:
    site_dir = tmp_path / "site"
    _make_published_site(
        site_dir,
        dataset_name="sales",
        version_specs=[
            {"version": "1.0.0", "expired": "2026-12-29T00:00:00Z"},
            {"version": "1.1.0", "withdrawn": "bad data"},
            {"version": "1.2.0", "message": "Good release"},
        ],
    )
    h = host.Host(name="local", url="http://localhost:8000/", store=store.LocalStore(site_dir))

    # Record all versions and lifecycle marks into releases/.
    releases.record(h)
    rec = releases.Recorded.read(h.store)
    assert (Version(1, 0, 0), None) in rec.records
    assert (Version(1, 0, 0), manifest.EXPIRED) in rec.records
    assert (Version(1, 1, 0), None) in rec.records
    assert (Version(1, 1, 0), manifest.WITHDRAWN) in rec.records
    assert (Version(1, 2, 0), None) in rec.records

    # Current check succeeds when list matches records.
    cur = releases.current(h.store)
    assert cur is not None
    rec.check(versions.version_list(h))

    # Delete datapackage.json completely and verify current() detects lost version.
    (site_dir / "datapackage.json").unlink()
    with pytest.raises(FdlError, match="run `fdl repair` first"):
        releases.current(h.store)

    # Repair reconstructs datapackage.json from releases/.
    repaired_versions, changed = releases.repair(h)
    assert changed is True
    assert [str(v.number) for v in repaired_versions] == ["1.0.0", "1.1.0", "1.2.0"]
    assert repaired_versions[0].expired == "2026-12-29T00:00:00Z"
    assert repaired_versions[0].expiring is True
    assert repaired_versions[1].withdrawn == "bad data"
    assert repaired_versions[2].is_active()

    # Running repair again is a no-op once repaired.
    _, changed_again = releases.repair(h)
    assert changed_again is False


# ---------------------------------------------------------------------------
# serve.py tests
# ---------------------------------------------------------------------------


def test_serve_cors_range_index_and_shutdown(tmp_path: Path) -> None:
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "hello.txt").write_bytes(b"0123456789abcdef")
    ns_dir = site_dir / "rest" / "v1" / "namespaces"
    ns_dir.mkdir(parents=True)
    (ns_dir / "index.html").write_text('{"namespaces":[["main"]]}', encoding="utf-8")

    base_url, stop_event, thread = _start_local_server(site_dir, path_prefix="/ds/")
    try:
        with httpx.Client(follow_redirects=False) as client:
            # Redirect without trailing slash for root prefix.
            r_redir = client.get(base_url.rstrip("/"))
            assert r_redir.status_code == 307
            assert r_redir.headers["location"] == "/ds/"

            # CORS preflight OPTIONS.
            r_opt = client.options(f"{base_url}hello.txt")
            assert r_opt.status_code == 200
            assert r_opt.headers["access-control-allow-origin"] == "*"
            assert r_opt.headers["cache-control"] == "no-cache"

            # Full GET + HEAD.
            r_get = client.get(f"{base_url}hello.txt")
            assert r_get.status_code == 200
            assert r_get.content == b"0123456789abcdef"
            assert r_get.headers["accept-ranges"] == "bytes"
            assert r_get.headers["access-control-allow-origin"] == "*"
            assert r_get.headers["cache-control"] == "no-cache"

            r_head = client.head(f"{base_url}hello.txt")
            assert r_head.status_code == 200
            assert r_head.headers["content-length"] == "16"
            assert r_head.content == b""

            # Byte range requests.
            r_range = client.get(f"{base_url}hello.txt", headers={"Range": "bytes=2-5"})
            assert r_range.status_code == 206
            assert r_range.content == b"2345"
            assert r_range.headers["content-range"] == "bytes 2-5/16"

            r_suffix = client.get(f"{base_url}hello.txt", headers={"Range": "bytes=-4"})
            assert r_suffix.status_code == 206
            assert r_suffix.content == b"cdef"

            r_bad_range = client.get(f"{base_url}hello.txt", headers={"Range": "bytes=100-200"})
            assert r_bad_range.status_code == 416
            assert r_bad_range.headers["content-range"] == "bytes */16"

            # Directory index.html resolution without redirect.
            r_ns = client.get(f"{base_url}rest/v1/namespaces")
            assert r_ns.status_code == 200
            assert r_ns.json() == {"namespaces": [["main"]]}

            # Traversal and missing paths return 404.
            assert client.get(f"{base_url}../secret").status_code == 404
            assert client.get(f"{base_url}missing.json").status_code == 404
    finally:
        stop_event.set()
        thread.join(timeout=2.0)
        assert not thread.is_alive()


def test_serve_rejects_remote_url(tmp_path: Path) -> None:
    h = host.Host(
        name="prod",
        url="https://data.example.org/ds/",
        store=store.LocalStore(tmp_path),
    )
    with pytest.raises(FdlError, match="is not on this computer"):
        serve.create_server(h)


# ---------------------------------------------------------------------------
# read.py tests
# ---------------------------------------------------------------------------


def test_read_attach_and_secret_formatting() -> None:
    sql = read.attach("https://example.org/ds/rest", 'a"b', ["main.t"])
    assert sql == (
        'ATTACH \'x\' AS "a""b" '
        "(TYPE iceberg, ENDPOINT 'https://example.org/ds/rest', "
        "AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');"
    )
    assert "SCHEMA" not in read.attach("https://example.org/", "ds", ["other.t"])

    assert read.secret("https://example.org/ds/", AuthKind("bearer")) == (
        "CREATE SECRET fdl_auth (TYPE http, BEARER_TOKEN '<FDL_TOKEN>', "
        "SCOPE 'https://example.org/ds/');"
    )
    headers = AuthKind("headers", ("X-Id", "X-Key"))
    assert read.secret("https://example.org/ds/", headers) == (
        "-- If this host redirects to another host, DuckDB sends these headers there too.\n"
        "CREATE SECRET fdl_auth (TYPE http, EXTRA_HTTP_HEADERS MAP "
        "{'X-Id': '<X-Id>', 'X-Key': '<X-Key>'}, SCOPE 'https://example.org/ds/');"
    )


def test_read_dataset_log_and_urls_over_http(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    site_dir = tmp_path / "site"
    c1 = str(now_v7())
    c2 = str(now_v7())
    _make_published_site(
        site_dir,
        dataset_name="orders",
        version_specs=[
            {"version": "1.0.0", "commit": c1, "message": "First\nSecond line", "author": "Bob"},
            {"version": "1.1.0", "commit": c2, "message": "Latest", "author": "Alice"},
            {"version": "2.0.0", "withdrawn": "mistake", "author": "Alice"},
        ],
        with_rest=True,
    )
    base_url, stop_event, thread = _start_local_server(site_dir)
    try:
        ds = read.Dataset.open(tmp_path, from_url=base_url)
        lines = ds.log()
        assert lines[0].startswith("2.0.0  ")
        assert "(withdrawn: mistake)" in lines[0]
        assert any(line.startswith(f"1.1.0  {c2}") for line in lines)
        assert "    First" in lines
        assert "    Second line" in lines

        # Latest REST catalog URL vs pinned URL.
        assert ds.urls("latest", sql=False) == [f"{base_url}rest"]
        assert ds.urls("1.0.0", sql=False) == [f"{base_url}rest/{c1}"]

        # SQL mode with bearer token from FDL_TOKEN.
        monkeypatch.setenv("FDL_TOKEN", "my-secret-token")
        sql_lines = ds.urls("latest", sql=True)
        assert len(sql_lines) == 1
        assert "CREATE SECRET fdl_auth" in sql_lines[0]
        assert "my-secret-token" not in sql_lines[0]
        assert "ATTACH 'x' AS \"orders\"" in sql_lines[0]
        assert "DEFAULT_SCHEMA 'main'" in sql_lines[0]
    finally:
        stop_event.set()
        thread.join(timeout=2.0)


# ---------------------------------------------------------------------------
# export.py tests
# ---------------------------------------------------------------------------


def test_export_published_json_and_static_bundle(tmp_path: Path) -> None:
    site_dir = tmp_path / "site"
    readme_bytes = b"# Shop Dataset\nHello world.\n"
    _make_published_site(
        site_dir,
        dataset_name="shop",
        version_specs=[
            {
                "version": "1.0.0",
                "documents": [{"name": "README.md", "bytes": readme_bytes}],
            }
        ],
    )
    base_url, stop_event, thread = _start_local_server(site_dir)
    try:
        # Export to string (stdout mode).
        text = export.export(tmp_path, export.Options(from_url=base_url))
        assert text is not None
        parsed = json.loads(text)
        assert parsed["name"] == "shop"

        # Export to single file (-o).
        out_file = tmp_path / "exported.json"
        assert export.export(tmp_path, export.Options(from_url=base_url, output=out_file)) is None
        assert json.loads(out_file.read_text(encoding="utf-8"))["name"] == "shop"

        # Export static bundle (--out-dir).
        bundle_dir = tmp_path / "bundle"
        assert export.export(tmp_path, export.Options(from_url=base_url, out_dir=bundle_dir)) is None
        assert (bundle_dir / "datapackage.json").is_file()
        asset_file = bundle_dir / "assets" / sha256_bytes(readme_bytes)
        assert asset_file.read_bytes() == readme_bytes

        # Refuses to overwrite non-empty directory.
        with pytest.raises(FdlError, match="already exists and is not empty"):
            export.export(tmp_path, export.Options(from_url=base_url, out_dir=bundle_dir))
    finally:
        stop_event.set()
        thread.join(timeout=2.0)

    for bad in ("../assets/abc", "assets/nothex", "assets/" + "A" * 64, "assets/1234"):
        with pytest.raises(FdlError, match="invalid asset path"):
            export.validate_asset_path(bad)


# ---------------------------------------------------------------------------
# upstream.py tests
# ---------------------------------------------------------------------------


def test_upstream_validation() -> None:
    ok = upstream.declared(
        {manifest.DEPENDENCIES: {"shop": {"url": "https://example.com/shop", "version": "^2.0.0"}}},
        manifest.DEPENDENCIES,
    )
    assert ok["shop"].url == "https://example.com/shop/"

    for name, url, ver in (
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
    ):
        with pytest.raises(FdlError):
            upstream.declared(
                {manifest.DEPENDENCIES: {name: {"url": url, "version": ver}}},
                manifest.DEPENDENCIES,
            )


def test_upstream_dep_lifecycle_env_run_and_definitions(tmp_path: Path) -> None:
    # Set up upstream data site + entity definitions site.
    shop_dir = tmp_path / "shop_site"
    shop_id, _ = _make_published_site(
        shop_dir,
        dataset_name="shop",
        version_specs=[{"version": "1.0.0"}, {"version": "1.2.0"}],
        with_rest=True,
    )
    defs_dir = tmp_path / "defs_site"
    _make_published_site(
        defs_dir,
        dataset_name="geo_defs",
        version_specs=[
            {
                "version": "1.0.0",
                "entities": [
                    {
                        "name": "country_code",
                        "title": "ISO Country Code",
                        "fdl:formerNames": ["iso_country"],
                    },
                    {
                        "name": "register_only",
                        "register": {"table": "main.r", "field": "code"},
                    },
                ],
            }
        ],
        with_rest=False,
    )

    shop_url, stop_shop, t_shop = _start_local_server(shop_dir)
    defs_url, stop_defs, t_defs = _start_local_server(defs_dir)
    try:
        proj_dir = tmp_path / "my_proj"
        project.init_project(proj_dir, name="analytics")
        proj = project.Project.open(proj_dir)

        # add (default ^<latest>) + definitions.
        req_str, ver = upstream.dep_add(proj, "shop", shop_url)
        assert req_str == "^1.2.0"
        assert str(ver) == "1.2.0"

        req_def, ver_def = upstream.dep_add(proj, "geo", defs_url, version="^1.0.0")
        assert req_def == "^1.0.0"
        assert str(ver_def) == "1.0.0"

        # Verify lockfile contents and schema validity.
        lock_obj = upstream.read_lock(proj)
        assert lock_obj is not None
        assert lock_obj["dependencies"]["shop"]["version"] == "1.2.0"
        assert "catalog" not in lock_obj["dependencies"]["shop"]
        assert "entities" not in lock_obj["dependencies"]["geo"]

        # list.
        listed = upstream.dep_list(proj)
        assert f"dependency\tshop\t^1.2.0\t1.2.0\t{shop_url}" in listed
        assert f"dependency\tgeo\t^1.0.0\t1.0.0\t{defs_url}" in listed

        # lock --verify succeeds online.
        assert upstream.lock(proj, verify=True) == []

        # Publish 1.3.0 to shop and run update.
        _make_published_site(
            shop_dir,
            dataset_name="shop",
            ds_id=shop_id,
            version_specs=[{"version": "1.0.0"}, {"version": "1.2.0"}, {"version": "1.3.0"}],
            with_rest=True,
        )
        msgs = upstream.update(proj, ["shop"])
        assert msgs == ["updated shop: 1.2.0 -> 1.3.0"]

        # env_vars (offline) and run_command.
        ev = dict(upstream.env_vars(proj))
        assert ev["FDL_DEP_SHOP_VERSION"] == "1.3.0"
        assert ev["FDL_DEP_SHOP"].startswith(f"{shop_url}rest/")
        assert ev["FDL_DEP_SHOP_MANIFEST"].startswith(shop_url)
        assert "FDL_DEP_SHOP_TOKEN" not in ev

        rc = upstream.run_command(
            proj,
            [
                sys.executable,
                "-c",
                "import os, sys; sys.exit(0 if os.environ.get('FDL_DEP_SHOP_VERSION') == '1.3.0' else 1)",
            ],
        )
        assert rc == 0

        # Attach all pinned dependencies to a commit manifest.
        commit_manifest: dict[str, Any] = {
            "resources": [
                {
                    "name": "main.sales",
                    "type": "table",
                    "schema": {"fields": [{"name": "cc", "fdl:entity": "country_code"}]},
                }
            ]
        }
        upstream.attach(proj, commit_manifest)
        assert len(commit_manifest[manifest.DEPENDENCIES]) == 2
        assert {d["name"]: d["version"] for d in commit_manifest["dependencies"]} == {"shop": "1.3.0", "geo": "1.0.0"}
        assert "fdl:definitions" not in commit_manifest

        # remove cleans both datapackage.json and fdl-lock.json.
        upstream.dep_remove(proj, "shop")
        lock_after = upstream.read_lock(proj)
        assert lock_after is not None
        assert set(lock_after["dependencies"]) == {"geo"}
    finally:
        stop_shop.set()
        stop_defs.set()
        t_shop.join(timeout=2.0)
        t_defs.join(timeout=2.0)


def test_upstream_read_tables_dbt_lineage() -> None:
    def _model(alias: str, on: list[str]) -> dict[str, Any]:
        return {
            "resource_type": "model",
            "schema": "main",
            "alias": alias,
            "depends_on": {"nodes": on},
            "compiled_code": f"SELECT * FROM {alias}",
        }

    def _source(db: str, table: str) -> dict[str, Any]:
        return {"database": db, "schema": "s", "identifier": table}

    dbt = {
        "nodes": {
            "model.stg": _model("stg", ["source.a", "source.file", "model.base"]),
            "model.base": _model("base", ["seed.x"]),
            "model.mart": _model("Mart", ["model.stg", "source.b"]),
            "model.last": _model("last", ["model.mart"]),
            "seed.x": {"resource_type": "seed"},
        },
        "sources": {
            "source.a": _source("shop", "a"),
            "source.b": _source("shop", "b"),
            "source.file": _source("other", "c"),
        },
    }
    declared_deps = {
        "shop": upstream.DeclaredDep(
            url="https://example.com/shop/",
            version="^1.0.0",
            req=VersionReq.parse("^1.0.0"),
            requested={"url": "https://example.com/shop/", "version": "^1.0.0"},
        )
    }
    names = {n.lower(): n for n in ("main.Mart", "main.base", "main.last")}
    lineage = upstream.read_tables(dbt, declared_deps, names)

    assert {k: sorted(v.upstreams) for k, v in lineage.items() if v.upstreams} == {
        "main.last": ["shop.s.a", "shop.s.b"],
        "main.mart": ["shop.s.a", "shop.s.b"],
        "main.stg": ["shop.s.a"],
    }
    assert {k: sorted(v.own) for k, v in lineage.items() if v.own} == {
        "main.last": ["main.Mart"],
        "main.mart": ["main.base"],
        "main.stg": ["main.base"],
    }
    assert lineage["main.last"].sql == "SELECT * FROM last"


def test_registry_lock_is_portable_and_stale_declarations_fail_offline(tmp_path: Path, monkeypatch) -> None:
    site = tmp_path / "site"
    dataset_id, releases = _make_published_site(
        site, version_specs=[{"version": "1.2.1"}, {"version": "1.2.2"}, {"version": "2.0.0-rc.1"}]
    )
    root = tmp_path / "consumer"
    project.init_project(root, name="consumer")
    proj = project.Project.open(root)
    url = "https://data.queria.io/datasets/city/shop/"
    reads = []

    def fetch(base, key, scope):
        assert base == url
        reads.append(key)
        return (site / key).read_bytes()

    monkeypatch.setattr(http_auth, "fetch", fetch)
    upstream.dep_add(proj, "orders", url, package="city/shop")
    assert reads.count("datapackage.json") == 1
    assert proj.source()[manifest.DEPENDENCIES] == {"orders": "city/shop@^1.2.2"}
    upstream.dep_add(proj, "old", url, "1.2.1", package="city/shop")
    assert upstream.read_lock(proj)["dependencies"]["old"] == {
        "requested": "city/shop@1.2.1", "url": url, "version": "1.2.1", "id": dataset_id,
        "commit": releases[0]["fdl:commit"], "hash": releases[0]["hash"],
    }
    monkeypatch.setenv("FDL_REGISTRY", "https://example.org/elsewhere/")
    assert upstream.update(proj) == []
    assert upstream.lock(proj, verify=True) == []
    reads.clear()
    assert dict(upstream.env_vars(proj))["FDL_DEP_OLD_VERSION"] == "1.2.1"
    source = proj.source()
    source[manifest.DEPENDENCIES]["old"] = "city/other@1.2.1"
    proj.write_source(source)
    before = (root / "fdl-lock.json").read_bytes()
    with pytest.raises(FdlError, match="out of date"):
        upstream.env_vars(proj)
    with pytest.raises(FdlError, match="out of date"):
        upstream.run_command(proj, ["never-executed"])
    with pytest.raises(FdlError, match="out of date"):
        upstream.lock(proj, verify=True)
    assert not reads
    assert before == (root / "fdl-lock.json").read_bytes()


def test_lock_follows_legacy_manifest_path_without_persisting_it(tmp_path: Path) -> None:
    site = tmp_path / "site"
    ds_id, [release] = _make_published_site(site)
    root = tmp_path / "consumer"
    project.init_project(root, name="consumer")
    proj = project.Project.open(root)
    upstream.dep_add(proj, "orders", site.as_uri())
    before = (root / "fdl-lock.json").read_bytes()
    index = json.loads((site / "datapackage.json").read_text())
    index.pop("id")
    row = index["resources"][0]
    path = manifest.legacy_manifest_name(release["fdl:commit"])
    (site / path).parent.mkdir()
    (site / row["path"]).rename(site / path)
    row["path"] = path
    write_json(site / "datapackage.json", index)
    assert upstream.lock(proj, verify=True) == []
    assert (root / "fdl-lock.json").read_bytes() == before
    row["path"] = "other.json"
    write_json(site / "datapackage.json", index)
    with pytest.raises(FdlError, match="unexpected manifest path"):
        upstream.lock(proj, verify=True)
    row["path"] = path
    index["id"] = str(now_v7())
    assert index["id"] != ds_id
    write_json(site / "datapackage.json", index)
    with pytest.raises(FdlError, match="dataset id mismatch"):
        upstream.lock(proj, verify=True)


@pytest.mark.parametrize("change", ["missing", "extra", "url", "requirement", "version"])
def test_verify_rejects_lock_drift_before_fetching(
    tmp_path: Path, change: str,
) -> None:
    site = tmp_path / "site"
    _make_published_site(site)
    root = tmp_path / "consumer"
    project.init_project(root, name="consumer")
    proj = project.Project.open(root)
    for name in ("geo", "shop"):
        upstream.dep_add(proj, name, site.as_uri(), version="^1.0.0")

    path = root / "fdl-lock.json"
    lock = json.loads(path.read_text())
    entries = lock["dependencies"]
    name = "shop"
    if change == "missing":
        del entries[name]
    elif change == "extra":
        entries["old"] = entries[name]
        name = "old"
    elif change == "url":
        entries[name]["url"] = (tmp_path / "other").as_uri() + "/"
    elif change == "requirement":
        # The same pinned version still satisfies both requirements.
        entries[name]["requested"]["version"] = "~1.0.0"
    else:
        entries[name]["version"] = "2.0.0"
    original = json.dumps(lock).encode()
    path.write_bytes(original)
    site.rename(tmp_path / "offline")
    with pytest.raises(FdlError, match=f"dependencies/{name}"):
        upstream.lock(proj, verify=True)
    assert path.read_bytes() == original


def test_verify_does_not_rewrite_valid_lock_or_repair_remote_drift(tmp_path: Path) -> None:
    site = tmp_path / "site"
    _make_published_site(site)
    root = tmp_path / "consumer"
    project.init_project(root, name="consumer")
    proj = project.Project.open(root)
    upstream.dep_add(proj, "shop", site.as_uri())
    path = root / "fdl-lock.json"
    lock = json.loads(path.read_text())
    # Verification must preserve the original formatting.
    original = json.dumps(lock).encode()
    path.write_bytes(original)
    assert upstream.lock(proj, verify=True) == []
    assert path.read_bytes() == original

    published = site / manifest.manifest_name(lock["dependencies"]["shop"]["commit"])
    published.write_bytes(published.read_bytes() + b" ")
    with pytest.raises(FdlError, match="hash mismatch"):
        upstream.lock(proj, verify=True)
    assert path.read_bytes() == original
