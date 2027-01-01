"""End-to-end mirrors of legacy inventories and current Iceberg snapshots."""

from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
from pathlib import Path
from threading import Thread

import duckdb
import pytest

from published import catalog_only
from fdl import disk
from fdl.errors import FdlError
from fdl.mirror import mirror
from test_legacy_and_s3 import _stage_legacy_host, run_fdl


def scan(folder, commit, name):
    path = folder / ".fdl-mirror" / commit / name / "metadata/v1.metadata.json"
    with duckdb.connect() as db:
        db.execute("LOAD iceberg")
        return db.execute("SELECT * FROM iceberg_scan(?) ORDER BY 1", [str(path)]).fetchall()


@pytest.mark.parametrize("variant", ["alpha.8", "rc.1", "rc.2"])
def test_legacy(tmp_path, variant):
    _, site = _stage_legacy_host(tmp_path, variant)
    target = tmp_path / "copy here"
    result = run_fdl(tmp_path, "mirror", site.as_uri(), "copy here", "--version", "1.0.0", check=False)
    assert result.returncode == 0, result.stderr
    info = json.loads(result.stdout)
    commit = info["commit"]
    assert info["files"] == 6
    release = disk.read_object(target / "datapackage.json")["resources"][0]
    assert release["fdl:commit"] == commit
    assert (target / release["path"]).read_bytes() == (site / release["path"]).read_bytes()
    assert sorted(p.name for p in (target / "assets").iterdir()) == sorted(
        p.name for p in (site / "assets").iterdir()
    )
    assert scan(target, commit, "main.trimmed") == [(0,), (2,)]
    assert scan(target, commit, "main.plain") == [(0,), (1,), (2,)]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file creation and replacement")
def test_windows_fresh_mirrors(tmp_path):
    _, site = _stage_legacy_host(tmp_path, "alpha.8")
    for n in range(20):
        target = tmp_path / f"fresh {n}"
        info = mirror(site.as_uri(), target, "1.0.0")
        assert info["files"] == 6
        assert (target / "datapackage.json").is_file()


@contextmanager
def published(site, hits):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            hits[self.path] += 1
            if self.headers.get("Authorization") != "Bearer fixture":
                self.send_error(401)
                return
            if self.path == "/redirect/datapackage.json":
                self.send_response(302)
                self.send_header("Location", "/secret")
                self.end_headers()
                return
            path = site / self.path.lstrip("/")
            if not path.is_file():
                self.send_error(404)
                return
            data = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


def test_http_two_releases(tmp_path, monkeypatch):
    monkeypatch.setenv("FDL_TOKEN", "fixture")
    work, site, target = [tmp_path / x for x in ("work", "site", "copy")]
    work.mkdir()
    site.mkdir()
    hits = Counter()
    with published(site, hits) as url:
        with pytest.raises(FdlError, match="302"):
            mirror(url + "redirect", tmp_path / "redirect", interval_ms=0)
        assert not hits["/secret"]
        run_fdl(work, "init", "--name", "sample")
        run_fdl(work, "host", "add", str(site), "--url", url)
        source = work / "datapackage.json"
        package = disk.read_object(source)
        package["fdl:ducklake"] = {"catalog": "metadata.db", "path": "tables/"}
        package["licenses"] = ["CC0-1.0"]
        disk.write_json(source, package)
        commits = []
        for stage in range(2):
            with duckdb.connect() as db:
                db.execute("LOAD ducklake")
                db.execute(f"""ATTACH 'ducklake:{work.as_posix()}/metadata.db' AS lake
                    (DATA_PATH '{work.as_posix()}/tables/', DATA_INLINING_ROW_LIMIT 0)""")
                if stage == 0:
                    db.execute("CREATE TABLE lake.main.blank(n INTEGER)")
                    db.execute("CREATE TABLE lake.main.items AS SELECT * FROM range(4) t(n)")
                db.execute(f"DELETE FROM lake.main.items WHERE n = {stage + 1}")
                db.execute("DETACH lake")
            commit = run_fdl(work, "commit", "-m", f"release {stage}").stdout.strip()
            commits.append(commit)
            run_fdl(work, "publish", commit)
            catalog_only(site, commit)
            descriptor = disk.read_object(site / f"datapackage-{commit}.json")
            assert all("fdl:files" not in r for r in descriptor["resources"])
            if stage:
                previous = (target / "datapackage.json").read_bytes()
                key = f"catalog/{commit}/main.items/data/deletes.puffin"
                original = (site / key).read_bytes()
                (site / key).unlink()
                with pytest.raises(FdlError, match="missing"):
                    mirror(url, target, interval_ms=0)
                assert (target / "datapackage.json").read_bytes() == previous
                (site / key).write_bytes(original)
            assert mirror(url, target, interval_ms=0)["commit"] == commit
            rest = f"rest/{commit}/v1/namespaces/main/tables/items"
            assert (target / rest).read_bytes() == (site / rest).read_bytes()
            catalog = f"catalog/{commit}/main.items/data/deletes.puffin"
            assert (target / catalog).read_bytes() == (site / catalog).read_bytes()

        hits.clear()
        assert mirror(url, target, commits[0], 0)["commit"] == commits[0]
        assert not any(key.startswith("/tables/") for key in hits)
        table = next(
            p
            for p in (target / "tables").rglob("*.parquet")
            if not p.name.endswith("-delete.parquet")
        )
        table.write_bytes(b"x" * table.stat().st_size)
        mirror(url, target, interval_ms=0)
        key = table.relative_to(target)
        assert table.read_bytes() == (site / key).read_bytes()
        assert hits["/" + key.as_posix()] == 1

    assert scan(target, commits[0], "main.items") == [(0,), (2,), (3,)]
    assert scan(target, commits[1], "main.items") == [(0,), (3,)]
    assert scan(target, commits[1], "main.blank") == []


def test_reject_untrusted_keys_and_reuse(tmp_path):
    _, site = _stage_legacy_host(tmp_path, "alpha.8")
    root = tmp_path / "copy"
    root.mkdir()
    (root / "keep").write_bytes(b"keep")
    with pytest.raises(FdlError, match="empty folder"):
        mirror(site.as_uri(), root)
    assert (root / "keep").read_bytes() == b"keep"
    listing = disk.read_object(site / "datapackage.json")
    release = listing["resources"][0]
    doc = site / release["path"]
    descriptor = disk.read_object(doc)
    descriptor["resources"][0]["fdl:files"][0]["path"] = "tables/../../escape"
    disk.write_json(doc, descriptor)
    with pytest.raises(FdlError, match="SHA-256 mismatch"):
        mirror(site.as_uri(), tmp_path / "check")
    release["hash"] = "sha256:" + disk.sha256_file(doc)
    disk.write_json(site / "datapackage.json", listing)
    with pytest.raises(FdlError, match="invalid relative"):
        mirror(site.as_uri(), tmp_path / "check")
    assert not (tmp_path / "escape").exists()


def test_legacy_without_catalog_and_exclusive_lock(tmp_path):
    import sqlite3
    import shutil

    _, site = _stage_legacy_host(tmp_path, "alpha.8")
    shutil.rmtree(site / "catalog")
    shutil.rmtree(site / "rest")
    target = tmp_path / "copy"
    commit = mirror(site.as_uri(), target)["commit"]
    assert scan(target, commit, "main.trimmed") == [(0,), (2,)]
    db = sqlite3.connect(target / ".fdl-mirror/lock.db")
    try:
        db.execute("BEGIN IMMEDIATE")
        with pytest.raises(FdlError, match="cannot lock mirror"):
            mirror(site.as_uri(), target)
    finally:
        db.close()
    assert mirror(site.as_uri(), target)["commit"] == commit
