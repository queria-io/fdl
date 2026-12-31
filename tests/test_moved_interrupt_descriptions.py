"""Port of crates/fdl/tests/moved.rs (2 tests), interrupt.rs (1 test), and descriptions.rs (3 tests)."""

from __future__ import annotations

import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import sys
import threading
import time
from typing import Any

import duckdb
import pytest

FDL_BIN = str(Path(sys.executable).with_name("fdl"))


def run(directory: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, FDL_AUTHOR_NAME="Tester")
    return subprocess.run(
        [FDL_BIN, "-C", str(directory), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def fdl(directory: Path, args: list[str]) -> str:
    out = run(directory, args)
    assert out.returncode == 0, f"fdl {args!r}: {out.stderr}"
    return out.stdout.strip()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


def file_url(path: Path) -> str:
    uri = path.resolve().as_uri()
    return uri if uri.endswith("/") else uri + "/"


# ---------------------------------------------------------------------------
# moved.rs (2 tests)
# ---------------------------------------------------------------------------


def _init_moved_project(root: Path) -> None:
    fdl(root, ["init"])
    path = root / "datapackage.json"
    source = read_json(path)
    source["fdl:publish"] = {
        "h": {"url": "https://example.com/data/", "store": "../site"}
    }
    write_json(path, source)


def test_moved_project_can_compare_commit_and_push(tmp_path: Path) -> None:
    original = tmp_path / "shop"
    _init_moved_project(original)
    csv = tmp_path / "sales.csv"
    csv.write_text("id\n1\n", encoding="utf-8")
    fdl(original, ["table", "add", str(csv)])
    first = fdl(original, ["commit"])

    moved = tmp_path / "moved shop"
    original.rename(moved)
    assert "nothing to commit" in fdl(moved, ["status"])
    assert fdl(moved, ["commit"]) == "nothing to commit"
    fdl(moved, ["push"])

    csv.write_text("id\n1\n2\n", encoding="utf-8")
    fdl(moved, ["table", "add", str(csv)])
    second = fdl(moved, ["commit"])
    assert "1 to 2 rows" in fdl(moved, ["diff", first, second])
    fdl(moved, ["push"])


def test_unavailable_geometry_file_reuses_previous_crs(tmp_path: Path) -> None:
    root = tmp_path / "places"
    _init_moved_project(root)
    with duckdb.connect() as db:
        try:
            db.execute("LOAD ducklake")
        except Exception:
            db.execute("INSTALL ducklake; LOAD ducklake")
        db.execute(
            f"ATTACH 'ducklake:{root / 'metadata.db'}' AS l "
            f"(DATA_PATH '{root / 'tables'}/', DATA_INLINING_ROW_LIMIT 0);"
            "CREATE TABLE l.main.t AS SELECT 'POINT (1 2)'::GEOMETRY AS shape;"
            "DETACH l;"
        )
    path = root / "datapackage.json"
    source = read_json(path)
    source["fdl:ducklake"] = {"catalog": "metadata.db", "path": "tables/"}
    write_json(path, source)

    first = fdl(root, ["commit"])
    fdl(root, ["push"])
    (root / "tables").rename(root / "offline")
    (root / "README.md").write_text("Updated places", encoding="utf-8")
    second = fdl(root, ["commit"])
    assert first != second

    def kind(commit_id: str) -> Any:
        return read_json(
            root
            / ".fdl"
            / "commits"
            / commit_id
            / "catalog"
            / "main.t"
            / "metadata"
            / "v1.metadata.json"
        )["schemas"][0]["fields"][0]["type"]

    assert kind(first) == "geometry(OGC:CRS84)"
    assert kind(first) == kind(second)


# ---------------------------------------------------------------------------
# interrupt.rs (1 test)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(os.name != "posix", reason="Unix signals required")
def test_signals_release_the_writer_before_exit(tmp_path: Path) -> None:
    for sig_name, sig_num in (("INT", signal.SIGINT), ("TERM", signal.SIGTERM)):
        state_lock = threading.Lock()
        lock_body: list[bytes | None] = [None]
        ready_q: queue.Queue[None] = queue.Queue()
        cancel_pending = threading.Event()

        class S3MockHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                pass

            def _handle(self, method: str) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length) if length > 0 else b""
                path_only = self.path.split("?", 1)[0]
                if not path_only.endswith("/.fdl-publish.lock"):
                    # Hold the first read inside the critical section until cancelled.
                    ready_q.put(None)
                    cancel_pending.wait(timeout=15)
                    try:
                        self.send_response(503)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                    except OSError:
                        pass
                    return

                if method == "PUT":
                    with state_lock:
                        first = lock_body[0] is None
                        if_none_match = self.headers.get("If-None-Match", "")
                        if_match = self.headers.get("If-Match", "")
                        if (first and if_none_match != "*") or (
                            not first and if_match != '"owned"'
                        ):
                            self.send_response(412)
                            self.send_header("Content-Length", "0")
                            self.end_headers()
                            return
                        lock_body[0] = body
                    if first and sig_name == "TERM":
                        # The server has claimed the lock, but the CLI has no reply yet.
                        ready_q.put(None)
                        time.sleep(0.2)
                    self.send_response(200)
                    self.send_header("ETag", '"owned"')
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return

                # GET / HEAD
                with state_lock:
                    cur = lock_body[0]
                if cur is None:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("ETag", '"owned"')
                self.send_header("Content-Length", str(len(cur)))
                self.end_headers()
                if method != "HEAD":
                    self.wfile.write(cur)

            def do_GET(self) -> None:
                self._handle("GET")

            def do_HEAD(self) -> None:
                self._handle("HEAD")

            def do_PUT(self) -> None:
                self._handle("PUT")

        server = ThreadingHTTPServer(("127.0.0.1", 0), S3MockHandler)
        port = server.server_address[1]
        endpoint = f"http://127.0.0.1:{port}"
        srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
        srv_thread.start()

        work = tmp_path / f"sig_{sig_name}"
        work.mkdir()
        source = {
            "name": "test",
            "resources": [],
            "fdl:publish": {
                "test": {"url": f"{endpoint}/bucket/", "store": "s3://bucket/"}
            },
        }
        write_json(work / "datapackage.json", source)

        env = dict(os.environ)
        env.update(
            {
                "AWS_ENDPOINT_URL": endpoint,
                "AWS_REGION": "us-east-1",
                "AWS_ACCESS_KEY_ID": "fixture",
                "AWS_SECRET_ACCESS_KEY": "fixture",
                "AWS_SESSION_TOKEN": "",
                "NO_PROXY": "127.0.0.1",
            }
        )
        child = subprocess.Popen(
            [FDL_BIN, "-C", str(work), "repair"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + 20.0
            signalled = False
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    break
                if not signalled:
                    try:
                        ready_q.get_nowait()
                        child.send_signal(sig_num)
                        signalled = True
                    except queue.Empty:
                        pass
                time.sleep(0.01)
            else:
                child.kill()
                pytest.fail(f"Timed out waiting for fdl repair to exit on SIG{sig_name}")
            _, stderr = child.communicate(timeout=5)
        finally:
            cancel_pending.set()
            server.shutdown()
            server.server_close()
            srv_thread.join(timeout=2)

        assert (
            child.returncode == 1
        ), f"{sig_name} rc={child.returncode} stderr={stderr}"
        assert f"SIG{sig_name}" in stderr, stderr
        with state_lock:
            final_body = lock_body[0]
        assert final_body is not None, f"{sig_name}: lock was never written"
        released = json.loads(final_body.decode("utf-8"))
        assert released["owner"] is None, released
        assert isinstance(released.get("released"), str), released


# ---------------------------------------------------------------------------
# descriptions.rs (3 tests)
# ---------------------------------------------------------------------------


def _desc_project(tmp: Path) -> Path:
    root = tmp / "shop"
    csv = tmp / "sales.csv"
    csv.write_text("id,amount\n1,10\n2,20\n", encoding="utf-8")
    fdl(root, ["init"])
    fdl(root, ["table", "add", str(csv)])
    return root


def test_commit_and_query_descriptions(tmp_path: Path) -> None:
    root = _desc_project(tmp_path)
    site = tmp_path.resolve() / "site"
    site.mkdir()
    source = root / "datapackage.json"
    doc = read_json(source)
    doc["language"] = "en"
    doc["fdl:undescribed"] = "hidden"
    doc["title"] = {"en": "Shop", "ja": "店舗"}
    doc["fdl:publish"] = {
        "local": {
            "url": file_url(site),
            "store": str(site),
        }
    }
    doc["fdl:dbt"] = {"manifest": "target/manifest.json"}
    # Without a description, with only a guide, and visible against the default.
    for name in ("plain", "guided", "shown"):
        tbl = copy.deepcopy(doc["resources"][0])
        tbl["name"] = name
        if name == "shown":
            tbl["hidden"] = False
        doc["resources"].append(tbl)
    write_json(source, doc)

    (root / "guided.fdl.md").write_text(
        "---\ntable: main.guided\n---\n# How to read it\n", encoding="utf-8"
    )
    (root / "target").mkdir(exist_ok=True)
    (root / "target" / "ignored.fdl.yml").write_text("invalid", encoding="utf-8")
    dbt = {
        "nodes": {
            "model.shop.orders": {
                "name": "orders",
                "resource_type": "model",
                "schema": "main",
                "alias": "sales",
                "original_file_path": "models/orders.sql",
                "config": {"enabled": True, "materialized": "table"},
                "description": "One row per sale",
                "constraints": [{"type": "primary_key", "columns": ["id"]}],
                "columns": {
                    "amount": {"name": "amount", "description": "Total price"}
                },
            }
        }
    }
    write_json(root / "target" / "manifest.json", dbt)
    (root / "docs").mkdir()
    (root / "docs" / "overview.fdl.yml").write_text(
        "schema: main\ntitle: Store records\n", encoding="utf-8"
    )
    (root / "docs" / "guide.fdl.md").write_text(
        "---\ntable: main.sales\ntitle: Sales\ncolumns:\n  - name: amount\n    title: Price\n---\n# Reading the totals\n",
        encoding="utf-8",
    )

    checked = fdl(root, ["check"])
    assert (
        "document docs/guide.fdl.md" in checked.replace("\\", "/")
        and "sales" in checked
        and "Sales" in checked
        and "descriptions checked" in checked
    ), checked

    old_preview = run(root, ["preview"])
    assert old_preview.returncode == 2
    assert "fdl check" in old_preview.stderr, old_preview.stderr
    assert not (root / ".fdl").exists()

    commit = fdl(root, ["commit", "-m", "Update"])
    assert fdl(root, ["commit", "-m", "Update"]) == "nothing to commit"
    fdl(root, ["push"])

    manifest = read_json(site / f"datapackage-{commit}.json")
    assert manifest["title"] == "Shop"
    assert manifest["languages"] == ["en", "ja"]
    assert manifest["fdl:translations"] == {"ja": {"title": "店舗"}}
    assert "fdl:dbt" not in manifest
    assert "fdl:undescribed" not in manifest

    resources = manifest["resources"]
    sales = next(r for r in resources if r["name"] == "main.sales")
    assert sales["title"] == "Sales"
    assert sales["description"] == "One row per sale"
    # PR #239: table resource omits `path` and `fdl:files`.
    assert "path" not in sales
    assert "fdl:files" not in sales
    assert sales["schema"]["primaryKey"] == ["id"]
    amount = sales["schema"]["fields"][1]
    assert amount["title"] == "Price"
    assert amount["description"] == "Total price"

    tables = [
        (r["name"], r.get("fdl:hidden"))
        for r in resources
        if r.get("type") == "table"
    ]
    assert tables == [
        ("main.sales", None),
        ("main.plain", True),
        ("main.guided", None),
        ("main.shown", None),
    ]
    documents = [
        (r["name"], r["fdl:about"])
        for r in resources
        if r.get("type") != "table"
    ]
    assert documents == [
        ("README.md", [""]),
        ("docs/guide.fdl.md", ["main.sales"]),
        ("guided.fdl.md", ["main.guided"]),
    ]
    assert manifest["fdl:schemas"] == [{"name": "main", "title": "Store records"}]

    # Iceberg readers get the title and description in the dataset's language.
    def ice_table(name: str) -> Any:
        return read_json(
            site
            / "catalog"
            / commit
            / f"main.{name}"
            / "metadata"
            / "v1.metadata.json"
        )

    sales_ice = ice_table("sales")
    assert sales_ice["properties"]["comment"] == "Sales\nOne row per sale"
    fields = sales_ice["schemas"][0]["fields"]
    assert "doc" not in fields[0]
    assert fields[1]["doc"] == "Price\nTotal price"
    assert "comment" not in ice_table("plain")["properties"]

    # SQL reads the rest from the manifest.
    with duckdb.connect() as db:
        row = db.execute(
            "SELECT r.title FROM (SELECT unnest(resources) AS r FROM read_json(?)) "
            "WHERE r.name = 'main.sales'",
            [str(site / f"datapackage-{commit}.json")],
        ).fetchone()
        assert row is not None and row[0] == "Sales"


def test_errors_from_multiple_files_prevent_commit(tmp_path: Path) -> None:
    root = _desc_project(tmp_path)
    (root / "one.fdl.yml").write_text(
        "table: main.sales\ntitle: First\n", encoding="utf-8"
    )
    (root / "two.fdl.yml").write_text(
        "table: main.sales\ntitle: Second\n", encoding="utf-8"
    )
    (root / "three.fdl.yml").write_text(
        "table: main.unknown\ntitle: Missing\n", encoding="utf-8"
    )
    for command in ("check", "commit"):
        out = run(root, [command])
        assert out.returncode == 1, f"{command}: rc={out.returncode} stderr={out.stderr}"
        for name in ("one.fdl.yml", "two.fdl.yml", "three.fdl.yml"):
            assert name in out.stderr, out.stderr
        assert not (root / ".fdl").exists()


def test_dbt_keys_from_check_to_commit(tmp_path: Path) -> None:
    root = _desc_project(tmp_path)
    source = root / "datapackage.json"
    site = tmp_path.resolve() / "site"
    site.mkdir()
    doc = read_json(source)
    doc["fdl:publish"] = {
        "local": {
            "url": file_url(site),
            "store": str(site),
        }
    }
    doc["fdl:dbt"] = {"manifest": "manifest.json"}
    customer = copy.deepcopy(doc["resources"][0])
    customer["name"] = "customers"
    doc["resources"].append(customer)

    dbt_manifest = {
        "nodes": {
            "model.p.users": {
                "resource_type": "model",
                "name": "users",
                "alias": "customers",
                "schema": "main",
                "config": {"materialized": "table"},
                "columns": {
                    "id": {"name": "id", "constraints": [{"type": "unique"}]}
                },
            },
            "model.p.sales": {
                "resource_type": "model",
                "name": "sales",
                "schema": "main",
                "config": {"materialized": "table"},
                "depends_on": {"nodes": ["model.p.users"]},
                "constraints": [
                    {
                        "type": "foreign_key",
                        "columns": ["id"],
                        "to": "ref('users')",
                        "to_columns": ["id"],
                    }
                ],
            },
            "test.p.amount": {
                "resource_type": "test",
                "attached_node": "model.p.sales",
                "column_name": "amount",
                "depends_on": {"nodes": ["model.p.sales"]},
                "test_metadata": {
                    "name": "unique",
                    "kwargs": {"column_name": "amount"},
                },
            },
        }
    }
    write_json(root / "manifest.json", dbt_manifest)
    write_json(source, doc)

    before = fdl(root, ["check"])
    assert before.count("candidate\t") == 3, before
    assert "declared\t" not in before

    doc["fdl:dbt"]["import_constraints"] = True
    write_json(source, doc)
    after = fdl(root, ["check"])
    assert after.count("candidate\t") == 1, after
    assert after.count("declared\t") == 2, after

    commit_id = fdl(root, ["commit", "-m", "Keys"])
    fdl(root, ["push"])
    m = read_json(site / f"datapackage-{commit_id}.json")
    tables = {r["name"]: r for r in m["resources"]}
    assert tables["main.customers"]["schema"]["uniqueKeys"] == [["id"]]
    sales = tables["main.sales"]
    assert sales["schema"]["foreignKeys"][0]["reference"] == {
        "resource": "main.customers",
        "fields": ["id"],
    }
    assert sales["fdl:unchecked"] == []
    assert "uniqueKeys" not in sales["schema"]
    assert "foreign_keys" not in sales
