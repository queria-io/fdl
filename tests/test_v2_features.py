"""Dependencies, lock files, credentials and exports."""

from __future__ import annotations

import copy
from datetime import date, datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import threading
from typing import Any

import duckdb
import fastavro
from jsonschema import Draft202012Validator
import pytest
from referencing import Registry

from fdl.descriptions.rules import _build_format_checker
from fdl.disk import from_file_url

FDL_BIN = str(Path(sys.executable).with_name("fdl"))
MANIFEST_SCHEMA_PATH = (
    Path(__file__).resolve().parent.parent / "src" / "fdl" / "schemas" / "v2" / "manifest.json"
)


def run(
    directory: Path,
    args: list[str],
    envs: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["FDL_AUTHOR_NAME"] = "Tester"
    env.pop("FDL_TOKEN", None)
    env.pop("FDL_CREDENTIALS_FILE", None)
    if envs:
        env.update(envs)
    return subprocess.run(
        [FDL_BIN, "-C", str(directory), *args],
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )


def fdl(directory: Path, args: list[str], envs: dict[str, str] | None = None) -> str:
    out = run(directory, args, envs)
    assert out.returncode == 0, (
        f"fdl {args!r} failed (rc={out.returncode}):\n"
        f"stdout: {out.stdout}\nstderr: {out.stderr}"
    )
    return out.stdout.strip()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def file_url(path: Path) -> str:
    uri = path.resolve().as_uri()
    return uri if uri.endswith("/") else uri + "/"


def read_avro_entries(avro_path: Path) -> list[dict[str, Any]]:
    with io.BytesIO(avro_path.read_bytes()) as buf:
        return list(fastavro.reader(buf))


def bounds_map(items: Any) -> dict[int, bytes]:
    if isinstance(items, dict):
        return {int(k): v for k, v in items.items()}
    return {int(entry["key"]): entry["value"] for entry in (items or [])}


def publish_sample(root: Path, site: Path, csv_body: str, msg: str) -> tuple[str, str]:
    csv = root / "sales.csv"
    csv.write_text(csv_body, encoding="utf-8")
    if not (root / "datapackage.json").exists():
        fdl(root, ["init", "--name", "upstream_shop"])
        url = file_url(site)
        fdl(root, ["host", "add", str(site), "--url", url])
    fdl(root, ["table", "add", str(csv)])
    commit = fdl(root, ["commit", "-m", msg])
    pub_out = fdl(root, ["publish"])
    version = pub_out.split()[-1]
    return commit, version


def test_dependencies_lockfile_update_env_run_and_commit(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    up_root = base / "up"
    up_site = base / "up-site"
    up_root.mkdir()
    up_site.mkdir()

    # Publish 1.0.0 of upstream.
    c1, v1 = publish_sample(up_root, up_site, "id,amount\n1,100\n", "v1")
    assert v1 == "1.0.0"

    # Consumer dataset declares dependency via `fdl add`.
    down = base / "down"
    down.mkdir()
    fdl(down, ["init", "--name", "downstream"])
    up_url = file_url(up_site)
    missing = run(down, ["lock", "--verify"])
    assert missing.returncode != 0 and "fdl-lock.json" in missing.stderr
    assert not (down / "fdl-lock.json").exists()
    added = fdl(down, ["add", "places", up_url, "--version", "^1.0.0"])
    assert "1.0.0" in added, added

    # Reserved suffixes must be rejected.
    for bad in ("places_version", "places_manifest", "places_token"):
        out = run(down, ["add", bad, up_url])
        assert out.returncode != 0, f"{bad} should be rejected"

    # Lockfile conforms to v2/lock.json and records 1.0.0.
    lock = read_json(down / "fdl-lock.json")
    assert lock["lockfileVersion"] == 2
    assert lock["dependencies"]["places"]["version"] == "1.0.0"
    assert lock["dependencies"]["places"]["commit"] == c1
    assert set(lock["dependencies"]["places"]) == {"url", "requested", "version", "commit", "hash", "id"}
    assert lock["dependencies"]["places"]["requested"] == {"url": up_url, "version": "^1.0.0"}

    # CI must fail on a missing lock even if the dependency can be resolved.
    (down / "fdl-lock.json").unlink()
    assert run(down, ["lock", "--verify"]).returncode != 0
    assert not (down / "fdl-lock.json").exists()
    fdl(down, ["lock"])
    assert read_json(down / "fdl-lock.json") == lock

    # Publish 1.0.1 upstream: `fdl lock` keeps 1.0.0; `fdl update` bumps to 1.0.1.
    c2, v2 = publish_sample(up_root, up_site, "id,amount\n1,100\n2,200\n", "v1.0.1")
    assert v2 == "1.0.1"
    fdl(down, ["lock", "--verify"])
    assert read_json(down / "fdl-lock.json")["dependencies"]["places"]["version"] == "1.0.0"

    updated = fdl(down, ["update"])
    assert "1.0.0 -> 1.0.1" in updated, updated
    lock2 = read_json(down / "fdl-lock.json")
    assert lock2["dependencies"]["places"]["version"] == "1.0.1"
    assert lock2["dependencies"]["places"]["commit"] == c2

    # `fdl env` and `fdl run` work offline and expose MANIFEST and VERSION.
    env_out = fdl(down, ["env"])
    assert f"FDL_DEP_PLACES_MANIFEST={up_url}datapackage-{c2}.json" in env_out, env_out
    assert "FDL_DEP_PLACES_VERSION=1.0.1" in env_out, env_out

    run_out = fdl(
        down,
        ["run", "--", "sh", "-c", 'printf \'%s\' "$FDL_DEP_PLACES_VERSION"'],
    )
    assert run_out == "1.0.1"

    # Commit embeds `dependencies` using `version` and `commit` keys (not `fdl:version`/`fdl:commit`).
    down_csv = down / "summary.csv"
    down_csv.write_text("k,v\na,1\n", encoding="utf-8")
    fdl(down, ["table", "add", str(down_csv)])
    down_commit = fdl(down, ["commit", "-m", "Build from places"])
    manifest = read_json(down / ".fdl" / "commits" / down_commit / "datapackage.json")
    dep = manifest["dependencies"][0]
    assert dep["name"] == "places"
    assert dep["version"] == "1.0.1"
    assert dep["commit"] == c2
    assert "fdl:version" not in dep
    assert "fdl:commit" not in dep

    # `fdl list` and `fdl remove`.
    listed = fdl(down, ["list"])
    assert "places" in listed and "1.0.1" in listed, listed
    fdl(down, ["remove", "places"])
    assert "dependencies" not in read_json(down / "fdl-lock.json")


def test_export_stdout_file_meta_only_bundle_and_from(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    root = base / "meta_proj"
    root.mkdir()
    fdl(root, ["init", "--name", "catalog_demo"])

    # Add multilingual descriptions and guide WITHOUT any data files yet.
    dp = read_json(root / "datapackage.json")
    dp["language"] = "en"
    dp["title"] = {"en": "Catalog Demo", "ja": "カタログデモ"}
    dp["keywords"] = {"en": ["demo"], "ja": ["デモ"]}
    write_json(root / "datapackage.json", dp)
    (root / "sales.fdl.md").write_text(
        "---\ntable: main.sales\ntitle:\n  en: Sales\n  ja: 売上\n"
        "columns:\n  - name: id\n    description: Row ID\n---\n# Sales Guide\n",
        encoding="utf-8",
    )

    # `fdl export --meta-only` succeeds without Parquet files.
    stdout = fdl(root, ["export", "--meta-only"])
    exported = json.loads(stdout)
    assert exported["title"] == "Catalog Demo"
    assert exported["languages"] == ["en", "ja"]
    assert exported["fdl:translations"] == {
        "ja": {"title": "カタログデモ", "keywords": ["デモ"]}
    }
    assert "fdl:commit" not in exported
    assert "created" not in exported

    # `fdl export --meta-only --out-dir` writes host-identical bundle with frontmatter stripped.
    bundle = base / "bundle"
    fdl(root, ["export", "--meta-only", "--out-dir", str(bundle)])
    b_dp = read_json(bundle / "datapackage.json")
    guide_res = next(r for r in b_dp["resources"] if r["name"] == "sales.fdl.md")
    guide_body = (bundle / guide_res["path"]).read_text(encoding="utf-8")
    assert guide_body.strip() == "# Sales Guide"

    # Publish with real data and test `fdl export --from <URL>` and `-o FILE` and `fdl diff --from <URL>`.
    site = base / "site"
    site.mkdir()
    site_url = file_url(site)
    fdl(root, ["host", "add", str(site), "--url", site_url])
    csv = root / "sales.csv"
    csv.write_text("id,amount\n1,10\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    fdl(root, ["commit", "-m", "v1"])
    fdl(root, ["publish"])

    csv.write_text("id,amount\n1,10\n2,20\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    fdl(root, ["commit", "-m", "v2"])
    fdl(root, ["publish"])

    out_file = base / "exported.json"
    fdl(base, ["export", "--from", site_url, "1.0.0", "-o", str(out_file)])
    from_json = read_json(out_file)
    assert "fdl:commit" in from_json

    # `fdl diff --from <URL>` works without a local dataset directory.
    diff_out = fdl(base, ["diff", "--from", site_url, "1.0.0", "1.0.1"])
    assert "data changed, 1 to 2 rows" in diff_out, diff_out


def test_expire_deletes_commit_manifest_and_removes_hash(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    root = base / "exp"
    site = base / "exp-site"
    root.mkdir()
    site.mkdir()

    c1, v1 = publish_sample(root, site, "id,secret\n1,alice@example.com\n", "bad")
    c2, v2 = publish_sample(root, site, "id,secret\n1,redacted\n", "fixed")
    assert (v1, v2) == ("1.0.0", "1.0.1")
    assert (site / f"datapackage-{c1}.json").is_file()

    # Expire 1.0.0 -> deletes data AND datapackage-<c1>.json, drops hash & fdl:catalog.
    fdl(root, ["expire", "1.0.0", "--yes"])
    assert not (site / f"datapackage-{c1}.json").exists()
    assert (site / f"datapackage-{c2}.json").is_file()

    catalog = read_json(site / "datapackage.json")
    e1 = catalog["resources"][0]
    assert e1["fdl:version"] == "1.0.0"
    assert "fdl:expired" in e1
    assert "hash" not in e1
    assert "fdl:catalog" not in e1
    assert "created" in e1
    assert "fdl:published" in e1

    checkpoint = site / "expiration" / f"{c1}.json"
    done = read_json(checkpoint)
    assert done["commit"] == c1
    assert done["version"] == "1.0.0"
    assert done["hash"] == read_json(site / "releases" / "1.0.0.json")["hash"]

    # Pre-checkpoint writers also removed the descriptor after cleanup.
    checkpoint.unlink()
    # Repair preserves expired state without hash.
    fdl(root, ["repair"])
    catalog_repaired = read_json(site / "datapackage.json")
    assert "hash" not in catalog_repaired["resources"][0]

    c3, _ = publish_sample(root, site, "id,secret\n1,last\n", "last")
    fdl(root, ["expire", "1.0.1", "--yes"])
    assert (site / f"datapackage-{c3}.json").is_file()


def _start_raw_http_server(
    handler_fn,
) -> tuple[int, threading.Event, threading.Thread]:
    """Start a minimal localhost HTTP server using raw sockets (matching Rust TcpListener)."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    port = srv.getsockname()[1]
    srv.listen(32)
    srv.settimeout(0.2)
    stop = threading.Event()

    def serve() -> None:
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(5.0)
                f = conn.makefile("rb")
                req_line = f.readline().decode("latin-1")
                if not req_line:
                    continue
                parts = req_line.split()
                path = parts[1] if len(parts) > 1 else "/"
                auth: str | None = None
                while True:
                    line = f.readline().decode("latin-1")
                    if not line or line in ("\r\n", "\n"):
                        break
                    if ":" in line:
                        k, v = line.split(":", 1)
                        if k.strip().lower() == "authorization":
                            auth = v.strip()
                handler_fn(conn, path, auth)
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass
        srv.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    return port, stop, t


def test_http_credentials_enforce_fdl_token_scoping_and_path_boundaries(
    tmp_path: Path,
) -> None:
    base = tmp_path.resolve()
    root = base / "priv"
    site = base / "priv-site"
    root.mkdir()
    site.mkdir()

    seen: list[tuple[str, str | None]] = []
    lock = threading.Lock()

    def handle(conn: socket.socket, path: str, auth: str | None) -> None:
        with lock:
            seen.append((path, auth))
        if path.startswith("/a/"):
            rel = path[len("/a/") :]
        elif path.startswith("/ab/"):
            rel = path[len("/ab/") :]
        else:
            rel = ""
        target = site / rel
        if target.is_file():
            data = target.read_bytes()
            hdr = (
                f"HTTP/1.1 200 OK\r\nContent-Length: {len(data)}\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("ascii")
            conn.sendall(hdr + data)
        else:
            conn.sendall(
                b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            )

    port, stop, thread = _start_raw_http_server(handle)
    try:
        url_a = f"http://127.0.0.1:{port}/a/"
        url_ab = f"http://127.0.0.1:{port}/ab/"

        fdl(root, ["init", "--name", "priv_ds"])
        fdl(root, ["host", "add", str(site), "--url", url_a])
        csv = root / "sales.csv"
        csv.write_text("id\n1\n", encoding="utf-8")
        fdl(root, ["table", "add", str(csv)])
        fdl(root, ["commit", "-m", "v1"])
        fdl(root, ["publish"])

        # 1. Write credentials.toml for `/a` only (with 0600 permissions).
        creds = base / "credentials.toml"
        creds.write_text(
            f'["http://127.0.0.1:{port}/a"]\ntoken = "secret-a"\n',
            encoding="utf-8",
        )
        os.chmod(creds, 0o600)

        # `fdl log --from /a/` gets `secret-a`; `fdl log --from /ab/` gets NO token.
        fdl(base, ["log", "--from", url_a], {"FDL_CREDENTIALS_FILE": str(creds)})
        fdl(base, ["log", "--from", url_ab], {"FDL_CREDENTIALS_FILE": str(creds)})

        # `fdl url --sql --from /a/` must NOT leak `secret-a`.
        sql = fdl(
            base,
            ["url", "--sql", "--from", url_a],
            {"FDL_CREDENTIALS_FILE": str(creds)},
        )
        assert "secret-a" not in sql, f"raw token leaked in SQL: {sql}"
        assert "BEARER_TOKEN '<FDL_TOKEN>'" in sql, sql

        # 2. `FDL_TOKEN` must NEVER be sent to a dependency (`fdl add`),
        # whereas `FDL_DEP_PRIV_TOKEN` IS sent.
        consumer = base / "consumer"
        consumer.mkdir()
        fdl(consumer, ["init", "--name", "consumer"])
        fdl(
            consumer,
            ["add", "priv", url_ab, "--version", "^1.0.0"],
            {"FDL_TOKEN": "from-only-token", "FDL_CREDENTIALS_FILE": str(creds)},
        )
        fdl(
            consumer,
            ["update", "priv"],
            {"FDL_DEP_PRIV_TOKEN": "dep-token", "FDL_CREDENTIALS_FILE": str(creds)},
        )

        with lock:
            log = list(seen)
        assert any(
            p == "/a/datapackage.json" and a == "Bearer secret-a" for p, a in log
        ), log
        assert not any(
            p.startswith("/ab/") and a in ("Bearer secret-a", "Bearer from-only-token")
            for p, a in log
        ), f"credential leaked to /ab/: {log}"
        assert any(
            p == "/ab/datapackage.json" and a == "Bearer dep-token" for p, a in log
        ), log
    finally:
        stop.set()
        thread.join(timeout=2)


def test_new_publications_omit_paths_for_clean_deleted_and_renamed_tables(tmp_path: Path) -> None:
    """Only a table without deleted rows or renamed columns names its files in `path`."""
    base = tmp_path.resolve()
    root = base / "dl"
    site = base / "dl-site"
    root.mkdir()
    site.mkdir()
    fdl(root, ["init", "--name", "dl_safe"])
    url = file_url(site)
    fdl(root, ["host", "add", str(site), "--url", url])
    fdl(root, ["config", "ducklake", "metadata.db"])

    with duckdb.connect() as db:
        try:
            db.execute("LOAD ducklake")
        except Exception:
            db.execute("INSTALL ducklake; LOAD ducklake")
        db.execute(
            f"ATTACH 'ducklake:{root / 'metadata.db'}' AS l "
            f"(DATA_PATH '{root / 'tables'}/', DATA_INLINING_ROW_LIMIT 0);"
            "CREATE TABLE l.main.clean AS SELECT 1 AS id, 'ok' AS label;"
            "CREATE TABLE l.main.deleted AS SELECT unnest([1, 2]) AS id;"
            "DELETE FROM l.main.deleted WHERE id = 2;"
            "CREATE TABLE l.main.renamed AS SELECT 1 AS old_col;"
            "ALTER TABLE l.main.renamed RENAME COLUMN old_col TO new_col;"
            "DETACH l;"
        )

    commit = fdl(root, ["commit", "-m", "check safe paths"])
    local = read_json(root / ".fdl" / "commits" / commit / "datapackage.json")
    local_tables = [r for r in local["resources"] if r.get("type") == "table"]
    assert len(local_tables) == 3
    for tbl in local_tables:
        assert "path" not in tbl
        assert "fdl:files" not in tbl

    fdl(root, ["push"])
    manifest = read_json(site / f"datapackage-{commit}.json")
    pub_tables = {
        r["name"]: r for r in manifest["resources"] if r.get("type") == "table"
    }
    assert set(pub_tables) == {"main.clean", "main.deleted", "main.renamed"}
    for name, tbl in pub_tables.items():
        assert "path" not in tbl and "fdl:files" not in tbl, name
        assert (
            site / "catalog" / commit / name / "metadata" / "v1.metadata.json"
        ).is_file()


def test_add_temporal_bounds_and_nested_json_columns(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    root = base / "temp"
    site = base / "temp-site"
    root.mkdir()
    site.mkdir()
    fdl(root, ["init", "--name", "temporal_demo"])
    url = file_url(site)
    fdl(root, ["host", "add", str(site), "--url", url])

    parquet = base / "events.parquet"
    with duckdb.connect() as db:
        db.execute(
            f"""
            SET TimeZone = 'UTC';
            COPY (
              SELECT
                DATE '2026-01-15' AS d,
                TIME '09:30:00.123456' AS t,
                TIMESTAMP '2026-01-15 09:30:00.123456' AS ts,
                TIMESTAMPTZ '2026-01-15 09:30:00.123456+00' AS tstz,
                '{{"k":1}}'::JSON AS payload,
                {{'x': 10, 'y': 'hi'}} AS pt,
                [1, 2, 3] AS nums
              UNION ALL
              SELECT
                DATE '2026-12-31',
                TIME '23:59:59.5',
                TIMESTAMP '2026-12-31 23:59:59.5',
                TIMESTAMPTZ '2026-12-31 23:59:59.5+00',
                NULL,
                {{'x': 20, 'y': 'yo'}},
                [4]
            ) TO '{parquet}' (FORMAT PARQUET)
            """
        )

    fdl(root, ["table", "add", str(parquet)])
    commit = fdl(root, ["commit", "-m", "temporal and nested"])
    fdl(root, ["push"])

    manifest = read_json(site / f"datapackage-{commit}.json")
    events = next(r for r in manifest["resources"] if r["name"] == "main.events")
    fields = {f["name"]: f for f in events["schema"]["fields"]}
    assert fields["payload"]["fdl:type"] == "string"
    assert fields["pt"]["fdl:type"] == "struct"
    assert fields["nums"]["fdl:type"] == "list"

    # Verify Iceberg manifest carries the temporal lower/upper bounds as Iceberg binary encodings.
    entries = read_avro_entries(
        site / "catalog" / commit / "main.events" / "metadata" / "data.avro"
    )
    df = entries[0]["data_file"]
    lowers = bounds_map(df["lower_bounds"])
    uppers = bounds_map(df["upper_bounds"])

    epoch_date = date(1970, 1, 1)
    epoch_dt = datetime(1970, 1, 1, tzinfo=timezone.utc)

    def enc_date(y: int, m: int, d: int) -> bytes:
        return struct.pack("<i", (date(y, m, d) - epoch_date).days)

    def enc_time(h: int, mi: int, s: int, us: int) -> bytes:
        return struct.pack("<q", ((h * 3600 + mi * 60 + s) * 1_000_000) + us)

    def enc_ts(y: int, m: int, d: int, h: int, mi: int, s: int, us: int) -> bytes:
        dt = datetime(y, m, d, h, mi, s, us, tzinfo=timezone.utc)
        delta = dt - epoch_dt
        total_us = (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds
        return struct.pack("<q", total_us)

    expected = [
        ("d", enc_date(2026, 1, 15), enc_date(2026, 12, 31)),
        ("t", enc_time(9, 30, 0, 123456), enc_time(23, 59, 59, 500000)),
        (
            "ts",
            enc_ts(2026, 1, 15, 9, 30, 0, 123456),
            enc_ts(2026, 12, 31, 23, 59, 59, 500000),
        ),
        (
            "tstz",
            enc_ts(2026, 1, 15, 9, 30, 0, 123456),
            enc_ts(2026, 12, 31, 23, 59, 59, 500000),
        ),
    ]
    for col, lo, hi in expected:
        fid = int(fields[col]["fdl:id"])
        assert lowers[fid] == lo, f"{col} lower bound mismatch"
        assert uppers[fid] == hi, f"{col} upper bound mismatch"


def test_a_fresh_checkout_can_commit_restore_and_export_from_iceberg(
    tmp_path: Path,
) -> None:
    base = tmp_path.resolve()
    root = base / "legacy_shop"
    site = base / "legacy_site"
    root.mkdir()
    site.mkdir()

    fdl(root, ["init", "--name", "legacy_shop"])
    site_url = file_url(site)
    fdl(root, ["host", "add", str(site), "--url", site_url])
    csv = root / "sales.csv"
    csv.write_text("id,flag,amount\n1,true,100\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])

    src = read_json(root / "datapackage.json")
    src["language"] = "en"
    src["title"] = {"en": "Legacy Shop", "ja": "旧ショップ"}
    src["description"] = "Sales records"
    src["keywords"] = {"en": ["retail"], "ja": ["小売"]}
    src["synonyms"] = ["store"]
    src["licenses"] = [
        {
            "id": "CC-BY-4.0",
            "title": "Creative Commons Attribution 4.0 International",
            "url": "https://creativecommons.org/licenses/by/4.0/",
            "commercial_use": True,
            "share_alike": False,
            "attribution_required": True,
        }
    ]
    src["sources"] = [{"id": "pos", "title": "POS", "url": "https://example.org/pos"}]
    src["contributors"] = [
        {
            "id": "alice",
            "title": "Alice",
            "url": "https://example.org/alice",
            "roles": ["author"],
        }
    ]
    write_json(root / "datapackage.json", src)
    (root / "sales.fdl.yml").write_text(
        "table: main.sales\n"
        "title:\n  en: Sales\n  ja: 売上\n"
        "primary_key: [id]\n"
        "keywords: [orders]\n"
        "columns:\n"
        "  - name: id\n    rdfType: https://example.org/Sale\n    description: Sale ID\n"
        "  - name: flag\n    dimension: categorical\n"
        "  - name: amount\n    granularity: year\n",
        encoding="utf-8",
    )

    fdl(root, ["commit", "-m", "v1"])
    fdl(root, ["publish"])
    cat = read_json(site / "datapackage.json")
    shutil.rmtree(root / ".fdl")
    fdl(root, ["host", "add", str(site), "--url", site_url])

    exported_text = fdl(base, ["export", "--from", site_url])
    exported = json.loads(exported_text)
    schema_doc = json.loads(MANIFEST_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(
        schema_doc, registry=Registry(), format_checker=_build_format_checker()
    )
    errs = [str(e) for e in validator.iter_errors(exported)]
    assert not errs, f"exported manifest failed v2/manifest.json: {errs}"

    # 2. Recover the managed working catalog in a fresh checkout.
    fdl(root, ["ducklake", "fetch", "--to", "default"])
    assert (root / ".fdl" / "metadata.db").is_file()
    # Identical source produces `nothing to commit` (zero phantom diff).
    assert fdl(root, ["commit", "--to", "default"]) == "nothing to commit"

    # 3. Adding 1 row publishes as PATCH `1.0.1` (NOT minor).
    csv.write_text("id,flag,amount\n1,true,100\n2,false,200\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    c2 = fdl(root, ["commit", "--to", "default", "-m", "add row"])
    assert c2 != "nothing to commit"
    pub2 = fdl(root, ["publish"])
    assert "as 1.0.1" in pub2, f"expected patch 1.0.1, got: {pub2}"

    # 4. `restore 1.0.0`, `restore 1.0.0 --data-only`, `commit --data-only`, `commit --meta-only` all succeed.
    r_full = fdl(root, ["restore", "1.0.0", "-m", "Restore 1.0.0"])
    assert r_full
    r_data = fdl(root, ["restore", "1.0.0", "--data-only", "-m", "Restore data"])
    assert r_data
    # Reset to the original publication before testing partial commits.
    write_json(site / "datapackage.json", cat)
    (site / "releases" / "1.0.1.json").unlink()
    assert fdl(root, ["commit", "--to", "default"]) == "nothing to commit"
    # Both restores also reverted DuckLake. Reapply the edit before the data-only commit.
    fdl(root, ["table", "add", str(csv)])
    d_only = fdl(root, ["commit", "--to", "default", "--data-only", "-m", "data"])
    assert d_only != "nothing to commit"
    src["title"] = {"en": "Renamed Shop", "ja": "新ショップ"}
    write_json(root / "datapackage.json", src)
    m_only = fdl(root, ["commit", "--to", "default", "--meta-only", "-m", "meta"])
    assert m_only != "nothing to commit"


def test_a_missing_iceberg_manifest_blocks_restore_and_diff(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    root, site = base / "shop", base / "site"
    root.mkdir()
    site.mkdir()
    first, _ = publish_sample(root, site, "id\n1\n", "v1")
    publish_sample(root, site, "id\n1\n2\n", "v2")
    head = (root / ".fdl" / "HEAD").read_text(encoding="utf-8")

    (site / "catalog" / first / "main.sales" / "metadata" / "data.avro").unlink()
    for args in (
        ["restore", "1.0.0", "-m", "Back"],
        ["restore", "1.0.0", "--data-only", "-m", "Back"],
        ["diff", "1.0.0", "latest"],
    ):
        out = run(root, args)
        assert out.returncode != 0, f"{args!r} should fail"
        assert out.stderr and "Traceback" not in out.stderr, f"{args!r}: {out.stderr}"
    assert (root / ".fdl" / "HEAD").read_text(encoding="utf-8") == head


def test_columns_are_published_with_one_role(tmp_path: Path) -> None:
    root = tmp_path / "roles"
    root.mkdir()
    fdl(root, ["init"])
    src = read_json(root / "datapackage.json")
    src["language"] = "en"
    write_json(root / "datapackage.json", src)
    csv = root / "sales.csv"
    csv.write_text("city,city_name,year,kind,amount\n13101,x,2026,a,1\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])

    def describe(kind: str) -> None:
        text = (
            "table: main.sales\n"
            "columns:\n"
            "  - {name: city, rdfType: https://example.org/City}\n"
            "  - {name: city_name, example:form: name}\n"
            "  - {name: year, role: time, granularity: year}\n"
            f"  - {{name: kind, {kind}}}\n"
            "  - {name: amount, role: measure, unit: {en: people, ja: 人}, aggregate: sum}\n"
        )
        (root / "sales.fdl.yml").write_text(text, encoding="utf-8")

    describe("role: category, unit: kg")
    out = run(root, ["check"])
    assert out.returncode != 0
    assert "main.sales/columns/3/unit" in out.stderr, out.stderr

    describe("dimension: categorical")
    manifest = json.loads(fdl(root, ["export"]))
    table = next(r for r in manifest["resources"] if r["name"] == "main.sales")
    assert table["schema"]["fields"][0]["rdfType"] == "https://example.org/City"
    assert table["schema"]["fields"][1]["example:form"] == "name"
    keep = ("entity", "form", "granularity", "unit", "aggregate", "dimension", "role")
    marks = [
        {f"fdl:{k}": f[f"fdl:{k}"] for k in keep if f"fdl:{k}" in f}
        for f in table["schema"]["fields"]
    ]
    assert marks == [
        {},
        {},
        {"fdl:role": "time", "fdl:granularity": "year"},
        {"fdl:role": "category"},
        {"fdl:role": "measure", "fdl:unit": "people", "fdl:aggregate": "sum"},
    ]
    amount = table["schema"]["fields"][4]
    assert amount["fdl:translations"]["ja"]["unit"] == "人"


def test_expire_refuses_to_delete_when_kept_manifest_is_missing(
    tmp_path: Path,
) -> None:
    base = tmp_path.resolve()
    root = base / "exp_guard"
    site = base / "exp_guard_site"
    root.mkdir()
    site.mkdir()

    # Publish 1.0.0, then 1.1.0 with `shared`, then 1.1.1 changing only `sales`
    # so `shared` is referenced by BOTH 1.1.0 and 1.1.1.
    shared_csv = root / "shared.csv"
    shared_csv.write_text("k\na\n", encoding="utf-8")
    publish_sample(root, site, "id\n1\n", "v1")
    fdl(root, ["table", "add", str(shared_csv)])
    c2 = fdl(root, ["commit", "-m", "v2"])
    fdl(root, ["publish"])
    c3, _ = publish_sample(root, site, "id\n1\n2\n", "v3")

    metadata = site / "catalog" / c3 / "main.shared" / "metadata"
    entries = read_avro_entries(metadata / "data.avro")
    shared_uri = entries[0]["data_file"]["file_path"]
    shared_path = from_file_url(shared_uri)

    # Keep a catalog-only release while retiring a commits/<id>.json release.
    legacy_path = f"commits/{c2}.json"
    m2_path = site / legacy_path
    (site / "commits").mkdir(exist_ok=True)
    (site / f"datapackage-{c2}.json").rename(m2_path)
    record_path = site / "releases" / "1.1.0.json"
    entry = read_json(record_path)
    entry["path"] = legacy_path
    write_json(record_path, entry)
    index_path = site / "datapackage.json"
    cat_list = read_json(index_path)
    cat_list["resources"][1]["path"] = legacy_path
    write_json(index_path, cat_list)

    assert shared_path.is_file()
    before = index_path.read_bytes()
    for name in ("v1.metadata.json", "snap-1.avro", "data.avro"):
        path = metadata / name
        saved_bytes = path.read_bytes()
        path.unlink()
        out = run(root, ["expire", "1.1.0", "--yes"])
        assert out.returncode != 0, f"expired with missing {name}"
        assert index_path.read_bytes() == before, f"changed index with missing {name}"
        assert shared_path.is_file() and m2_path.is_file()
        path.write_bytes(saved_bytes)

    # A valid JSON table pointing at a different snapshot must stop deletion.
    rest_file = site / "rest" / c3 / "v1" / "namespaces" / "main" / "tables" / "shared"
    original_rest = rest_file.read_bytes()
    wrong = read_json(rest_file)
    wrong["metadata"]["current-snapshot-id"] = 1
    write_json(rest_file, wrong)
    out = run(root, ["expire", "1.1.0", "--yes"])
    assert out.returncode != 0
    assert index_path.read_bytes() == before
    assert shared_path.is_file() and m2_path.is_file()
    rest_file.write_bytes(original_rest)

    retained = site / f"datapackage-{c3}.json"
    saved_retained = retained.read_bytes()
    retained.unlink()

    # Expiring 1.1.0 MUST FAIL and delete nothing because kept latest (1.1.1) manifest is missing.
    dry = run(root, ["expire", "1.1.0"])
    assert dry.returncode != 0, "dry-run expire must fail on missing kept manifest"
    real = run(root, ["expire", "1.1.0", "--yes"])
    assert real.returncode != 0, "expire --yes must fail on missing kept manifest"
    assert shared_path.is_file(), "shared file of kept version was deleted!"
    assert m2_path.is_file(), "target manifest should remain untouched on abort"

    retained.write_bytes(saved_retained)
    fdl(root, ["expire", "1.1.0", "--yes"])
    assert not m2_path.exists()
    assert shared_path.is_file()


def test_export_out_dir_validates_paths_hashes_missing_docs_nonempty_and_atomic(
    tmp_path: Path,
) -> None:
    base = tmp_path.resolve()
    root = base / "exp_sec"
    site = base / "exp_sec_site"
    root.mkdir()
    site.mkdir()

    c1, _ = publish_sample(root, site, "id\n1\n", "v1")
    site_url = file_url(site)

    # 1. Non-empty existing output directory must be refused without touching existing files.
    existing = base / "nonempty"
    existing.mkdir()
    (existing / "datapackage.json").write_text("KEEP-ME", encoding="utf-8")
    out = run(base, ["export", "--from", site_url, "--out-dir", str(existing)])
    assert out.returncode != 0, "must refuse non-empty output dir"
    assert (existing / "datapackage.json").read_text(encoding="utf-8") == "KEEP-ME"

    out_local = run(root, ["export", "--out-dir", str(existing)])
    assert out_local.returncode != 0, "local export must refuse non-empty dir"

    def rewrite_manifest(m: dict[str, Any]) -> None:
        raw = json.dumps(m, indent=2).encode("utf-8")
        h = f"sha256:{hashlib.sha256(raw).hexdigest()}"
        (site / f"datapackage-{c1}.json").write_bytes(raw)
        cat = read_json(site / "datapackage.json")
        cat["resources"][0]["hash"] = h
        write_json(site / "datapackage.json", cat)

    # 2. Malicious document path (`.git/config`) must be rejected and leave no output dir.
    orig_m = read_json(site / f"datapackage-{c1}.json")
    bad_m = copy.deepcopy(orig_m)
    readme_idx = next(
        i for i, r in enumerate(bad_m["resources"]) if r["name"] == "README.md"
    )
    real_asset_rel = bad_m["resources"][readme_idx]["path"]
    real_asset_bytes = (site / real_asset_rel).read_bytes()
    bad_m["resources"][readme_idx]["path"] = ".git/config"
    (site / ".git").mkdir(exist_ok=True)
    (site / ".git" / "config").write_bytes(b"pwned")
    rewrite_manifest(bad_m)
    bad_out = base / "out_bad_path"
    out = run(base, ["export", "--from", site_url, "--out-dir", str(bad_out)])
    assert out.returncode != 0, "must reject non-asset path .git/config"
    assert not bad_out.exists(), "must leave no partial output dir on failure"

    # Restore valid manifest, then tamper with the asset bytes -> SHA-256 mismatch.
    rewrite_manifest(orig_m)
    (site / real_asset_rel).write_bytes(b"tampered-bytes")
    tamper_out = base / "out_tampered"
    out = run(base, ["export", "--from", site_url, "--out-dir", str(tamper_out)])
    assert out.returncode != 0, "must reject SHA-256 tampered asset"
    assert not tamper_out.exists(), "must leave no partial output dir on hash failure"

    # 3. Missing document on host (404) must error, NOT silently skip.
    (site / real_asset_rel).unlink()
    missing_out = base / "out_missing"
    out = run(base, ["export", "--from", site_url, "--out-dir", str(missing_out)])
    assert out.returncode != 0, "must fail when document is missing"
    assert not missing_out.exists(), "must leave no partial output dir on 404"

    # Restoring valid bytes succeeds cleanly into a new directory.
    (site / real_asset_rel).write_bytes(real_asset_bytes)
    ok_out = base / "out_ok"
    fdl(base, ["export", "--from", site_url, "--out-dir", str(ok_out)])
    assert (ok_out / "datapackage.json").is_file()
    assert (ok_out / real_asset_rel).is_file()


def test_lockfile_validates_catalog_tampering_newlines_and_dataset_id_change(
    tmp_path: Path,
) -> None:
    base = tmp_path.resolve()
    up_root = base / "up"
    up_site = base / "up_site"
    up_root.mkdir()
    up_site.mkdir()
    publish_sample(up_root, up_site, "id\n1\n", "v1")

    down = base / "down"
    down.mkdir()
    fdl(down, ["init", "--name", "down"])
    up_url = file_url(up_site)
    fdl(down, ["add", "up", up_url, "--version", "^1.0.0"])

    lock_path = down / "fdl-lock.json"
    orig_lock = read_json(lock_path)

    # 1. Tampering `catalog` to another host must fail BOTH `lock --verify` and `env`.
    bad_cat = copy.deepcopy(orig_lock)
    bad_cat["dependencies"]["up"]["catalog"] = "https://evil.example/rest/fake"
    write_json(lock_path, bad_cat)
    assert run(down, ["lock", "--verify"]).returncode != 0
    assert run(down, ["env"]).returncode != 0

    # 2. Injecting newline into `url`, `version`, or `path` must fail `env`.
    for field, val in (
        ("url", f"{up_url}\nEVIL=1"),
        ("version", "1.0.0\nEVIL=1"),
        ("path", "datapackage-1.json\nEVIL=1"),
    ):
        inj = copy.deepcopy(orig_lock)
        inj["dependencies"]["up"][field] = val
        write_json(lock_path, inj)
        out = run(down, ["env"])
        assert out.returncode != 0, f"newline injection in {field} must fail"

    # Restore valid lockfile, then replace upstream host with a dataset with a DIFFERENT `id`.
    write_json(lock_path, orig_lock)
    other_root = base / "other_up"
    other_site = base / "other_site"
    other_root.mkdir()
    other_site.mkdir()
    publish_sample(other_root, other_site, "id\n99\n", "other")
    shutil.rmtree(up_site)
    other_site.rename(up_site)
    out = run(down, ["update"])
    assert (
        out.returncode != 0 and "changed dataset id" in out.stderr
    ), f"expected dataset id mismatch error, got: {out.stderr}"


@pytest.mark.skipif(os.name != "posix", reason="Unix permissions and /bin/sh required")
def test_http_auth_blocks_same_host_redirect_leak_encoded_traversal_and_caches_process(
    tmp_path: Path,
) -> None:
    base = tmp_path.resolve()
    root = base / "ds"
    site = base / "site"
    root.mkdir()
    site.mkdir()

    seen: list[tuple[str, str | None]] = []
    lock = threading.Lock()

    def handle(conn: socket.socket, path: str, auth: str | None) -> None:
        with lock:
            seen.append((path, auth))
        if path == "/redir/datapackage.json":
            conn.sendall(
                b"HTTP/1.1 302 Found\r\n"
                b"Location: /outside/target.json?X-Amz-Signature=LEAKME\r\n"
                b"Content-Length: 0\r\nConnection: close\r\n\r\n"
            )
            return
        if path.startswith("/outside/"):
            conn.sendall(
                b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            )
            return
        rel = path[len("/a/") :] if path.startswith("/a/") else ""
        target = site / rel
        if target.is_file():
            data = target.read_bytes()
            hdr = (
                f"HTTP/1.1 200 OK\r\nContent-Length: {len(data)}\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("ascii")
            conn.sendall(hdr + data)
        else:
            conn.sendall(
                b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            )

    port, stop, thread = _start_raw_http_server(handle)
    try:
        url_a = f"http://127.0.0.1:{port}/a/"
        fdl(root, ["init", "--name", "sec_ds"])
        fdl(root, ["host", "add", str(site), "--url", url_a])
        csv = root / "sales.csv"
        csv.write_text("id\n1\n", encoding="utf-8")
        fdl(root, ["table", "add", str(csv)])
        c1 = fdl(root, ["commit", "-m", "v1"])
        fdl(root, ["publish"])

        # 1. credential_process runs ONCE across `fdl export --from /a/ --out-dir`.
        counter = base / "proc_count"
        script = base / "cred.sh"
        script.write_text(
            f"echo x >> '{counter}'\necho proc-tok-1\n", encoding="utf-8"
        )
        creds = base / "credentials.toml"
        creds.write_text(
            f'["http://127.0.0.1:{port}/a"]\n'
            f'credential_process = ["/bin/sh", "{script}"]\n'
            f'["http://127.0.0.1:{port}/redir"]\n'
            'token = "redir-secret"\n',
            encoding="utf-8",
        )
        os.chmod(creds, 0o600)

        bundle = base / "proc_bundle"
        fdl(
            base,
            ["export", "--from", url_a, "--out-dir", str(bundle)],
            {"FDL_CREDENTIALS_FILE": str(creds)},
        )
        assert (
            len(counter.read_text(encoding="utf-8").splitlines()) == 1
        ), "credential_process must be cached within a single CLI run"

        # 2. Same-host redirect `/redir/datapackage.json` -> `/outside/target.json?X-Amz-Signature=LEAKME`
        # must NOT send `redir-secret` to `/outside/` and must NOT print `LEAKME` in stderr.
        redir_url = f"http://127.0.0.1:{port}/redir/"
        out = run(
            base,
            ["log", "--from", redir_url],
            {"FDL_CREDENTIALS_FILE": str(creds)},
        )
        assert out.returncode != 0
        assert "LEAKME" not in out.stderr, f"signed URL query leaked: {out.stderr}"

        # 3. Encoded traversal (`%2e%2e/outside.json`) in catalog `path` must be rejected before hitting the server.
        cat = read_json(site / "datapackage.json")
        cat["resources"][0]["path"] = f"%2e%2e/outside-{c1}.json"
        write_json(site / "datapackage.json", cat)
        out = run(
            base,
            ["export", "--from", url_a],
            {"FDL_CREDENTIALS_FILE": str(creds)},
        )
        assert out.returncode != 0, "encoded traversal must be rejected"

        with lock:
            log = list(seen)
        assert any(
            p == "/redir/datapackage.json" and a == "Bearer redir-secret"
            for p, a in log
        ), log
        assert not any(
            p.startswith("/outside/") and a is not None for p, a in log
        ), f"leaked auth to /outside/ on same-host redirect: {log}"
        assert not any(
            "outside-" in p for p, _ in log
        ), f"encoded traversal reached the HTTP server: {log}"
    finally:
        stop.set()
        thread.join(timeout=2)


def test_renamed_commands_exit_with_code_2_and_are_hidden_from_help(
    tmp_path: Path,
) -> None:
    base = tmp_path.resolve()
    help_text = fdl(base, ["--help"])
    for line in help_text.splitlines():
        trimmed = line.lstrip()
        for old in ("dep ", "preview ", "fetch "):
            assert not trimmed.startswith(
                old
            ), f"old command {old!r} must not appear in --help:\n{help_text}"
    assert "table" in help_text and "ducklake" in help_text and "check" in help_text

    for args, expected in (
        (["preview"], "fdl check"),
        (["fetch"], "fdl ducklake fetch"),
        (["fetch", "--pushed"], "fdl ducklake fetch"),
    ):
        out = run(base, args)
        assert (
            out.returncode == 2
        ), f"fdl {args!r} should exit with code 2, got {out.returncode}"
        assert (
            expected in out.stderr
        ), f"fdl {args!r} stderr should mention {expected!r}: {out.stderr}"


def test_publish_commits_pushes_and_follows_all_four_selection_rules(
    tmp_path: Path,
) -> None:
    base = tmp_path.resolve()
    root = base / "shop"
    site = base / "site"
    root.mkdir()
    site.mkdir()

    # 1. Fresh dataset: `init` -> `table add` -> `publish -m` directly becomes 1.0.0.
    fdl(root, ["init", "--name", "shop"])
    site_url = file_url(site)
    fdl(root, ["host", "add", str(site), "--url", site_url])
    csv = root / "sales.csv"
    csv.write_text("id,amount\n1,100\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    pub1 = fdl(root, ["publish", "-m", "Initial release"])
    c1 = (root / ".fdl" / "HEAD").read_text(encoding="utf-8").strip()
    assert f"pushed {c1} to {site_url}" in pub1, pub1
    assert f"published {c1} as 1.0.0" in pub1, pub1

    # 2. No changes: `publish` and `publish -m` print `nothing to publish` (exit 0) without a new version.
    assert fdl(root, ["publish"]) == "nothing to publish"
    assert fdl(root, ["publish", "-m", "No-op"]) == "nothing to publish"
    assert len(read_json(site / "datapackage.json")["resources"]) == 1

    # 3. Rule 4: updating data and running bare `publish` auto-commits, pushes, and publishes 1.0.1.
    csv.write_text("id,amount\n1,100\n2,200\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    pub2 = fdl(root, ["publish"])
    assert "as 1.0.1" in pub2, pub2

    # 4. Rule 1: explicit COMMIT conflicts with -m / --data-only / --meta-only.
    for bad in (
        ["publish", c1, "-m", "nope"],
        ["publish", c1, "--data-only"],
        ["publish", c1, "--meta-only"],
    ):
        out = run(root, bad)
        assert out.returncode == 2, f"expected conflict (exit 2) for {bad!r}, got {out.returncode}"

    # 5. Rule 3 (`restore` -> `publish`): managed DuckLake now matches the restored
    # commit. Keep the original restore provenance and avoid a spurious warning.
    c_restore = fdl(root, ["restore", "1.0.0", "-m", "Rollback to 1.0.0"])
    out_source = run(root, ["publish", "-m", "Rollback"])
    assert out_source.returncode == 0, out_source.stderr
    assert out_source.stdout.strip() == "nothing to publish"
    assert f"run `fdl publish {c_restore}`" in out_source.stderr, out_source.stderr

    out_restore = run(root, ["publish"])
    assert out_restore.returncode == 0, out_restore.stderr
    assert f"published {c_restore} as 1.0.2" in out_restore.stdout, out_restore.stdout
    assert "not included" not in out_restore.stderr, out_restore.stderr
    m_restore = read_json(site / f"datapackage-{c_restore}.json")
    assert m_restore["fdl:restored"] == c1
    sales_res = next(r for r in m_restore["resources"] if r["name"] == "main.sales")
    assert "path" not in sales_res and "fdl:files" not in sales_res
    entries = read_avro_entries(
        site / "catalog" / c_restore / "main.sales" / "metadata" / "data.avro"
    )
    assert len(entries) == 1
    assert entries[0]["data_file"]["record_count"] == 1

    # 6. Rule 3 (`commit --meta-only` -> `publish`): change both data (3 rows) and metadata (title),
    # commit only metadata, then `publish` publishes metadata without the 3-row data and warns on stderr.
    csv.write_text("id,amount\n1,100\n2,200\n3,300\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    dp = read_json(root / "datapackage.json")
    dp["title"] = "Shop Updated"
    write_json(root / "datapackage.json", dp)
    c_meta = fdl(root, ["commit", "--meta-only", "-m", "Update title"])
    out_meta = run(root, ["publish"])
    assert out_meta.returncode == 0, out_meta.stderr
    assert f"published {c_meta} as 1.0.3" in out_meta.stdout, out_meta.stdout
    assert (
        "not included" in out_meta.stderr
    ), f"expected uncommitted data warning: {out_meta.stderr}"
    m_meta = read_json(site / f"datapackage-{c_meta}.json")
    assert m_meta["title"] == "Shop Updated"
    sales_meta = next(r for r in m_meta["resources"] if r["name"] == "main.sales")
    assert "path" not in sales_meta and "fdl:files" not in sales_meta
    entries_meta = read_avro_entries(
        site / "catalog" / c_meta / "main.sales" / "metadata" / "data.avro"
    )
    assert len(entries_meta) == 1
    assert entries_meta[0]["data_file"]["record_count"] == 1

    # 7. Rule 2 (`publish --data-only`): now publish the 3-row data directly.
    pub_data = fdl(root, ["publish", "--data-only", "-m", "Three rows"])
    assert "as 1.0.4" in pub_data, pub_data

    # 8. Push failure after commit keeps the commit, includes its ID in the error,
    # and a follow-up `fdl publish` finishes publishing the exact same commit ID.
    root2 = base / "retry_shop"
    site2 = base / "retry_site"
    root2.mkdir()
    site2.mkdir()
    fdl(root2, ["init", "--name", "retry_shop"])
    site2_url = file_url(site2)
    fdl(root2, ["host", "add", str(site2), "--url", site2_url])
    csv2 = root2 / "sales.csv"
    csv2.write_text("id,amount\n1,10\n", encoding="utf-8")
    fdl(root2, ["table", "add", str(csv2)])
    # Place a regular file at `site2/tables` so `commit` succeeds and `push` fails.
    (site2 / "tables").write_text("blocker", encoding="utf-8")
    failed = run(root2, ["publish", "-m", "First try"])
    assert failed.returncode != 0, "push should fail while blocked"
    kept_id = (root2 / ".fdl" / "HEAD").read_text(encoding="utf-8").strip()
    assert (
        kept_id in failed.stderr
    ), f"error should name kept commit {kept_id}: {failed.stderr}"
    # Unblock and retry `fdl publish`: finishes publishing the exact same commit ID.
    (site2 / "tables").unlink()
    retried = fdl(root2, ["publish"])
    assert f"pushed {kept_id} to {site2_url}" in retried, retried
    assert f"published {kept_id} as 1.0.0" in retried, retried


def test_publish_key_guarantees_and_semantic_change(tmp_path: Path) -> None:
    root, site = tmp_path / "writer", tmp_path / "host"
    root.mkdir()
    site.mkdir()
    assert publish_sample(root, site, "id,amount\n1,100\n", "initial")[1] == "1.0.0"

    def publish(key: str, *flags: str) -> str:
        doc = read_json(root / "datapackage.json")
        table = doc["resources"][0]
        if key:
            table.setdefault("schema", {})["primaryKey"] = [key]
        else:
            table["schema"].pop("primaryKey")
        write_json(root / "datapackage.json", doc)
        return fdl(root, ["publish", "-m", "key change", *flags]).split()[-1]

    assert publish("id") == "1.1.0"
    assert publish("amount", "--minor") == "2.0.0"
    assert publish("") == "3.0.0"
    doc = read_json(root / "datapackage.json")
    doc["description"] = "Amounts are now in thousands"
    write_json(root / "datapackage.json", doc)
    assert "as 4.0.0" in fdl(root, ["publish", "--major", "-m", "new unit"])
