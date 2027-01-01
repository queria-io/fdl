"""The whole life of a dataset through the command: import, commit, publish, read, restore, expire."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import queue
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from typing import Any

import duckdb
import fastavro
import jsonschema
from published import catalog_only
import pytest

from fdl.disk import from_file_url
from fdl.uuidv7 import now_v7

FDL_BIN = str(Path(sys.executable).with_name("fdl"))
REPO_ROOT = Path(__file__).resolve().parent.parent
LEGACY_FIXTURES = REPO_ROOT / "tests" / "fixtures" / "legacy"
V2_MANIFEST_SCHEMA = REPO_ROOT / "src" / "fdl" / "schemas" / "v2" / "manifest.json"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def run(
    directory: Path,
    args: list[str],
    *,
    env_extra: dict[str, str] | None = None,
    env_remove: list[str] | None = None,
    stdin_devnull: bool = False,
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["FDL_AUTHOR_NAME"] = "Tester"
    if env_remove:
        for k in env_remove:
            env.pop(k, None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [FDL_BIN, "-C", str(directory), *args],
        env=env,
        capture_output=True,
        encoding="utf-8",
        stdin=subprocess.DEVNULL if stdin_devnull else None,
        timeout=120,
    )


def fdl(
    directory: Path,
    args: list[str],
    *,
    env_extra: dict[str, str] | None = None,
    env_remove: list[str] | None = None,
) -> str:
    out = run(directory, args, env_extra=env_extra, env_remove=env_remove)
    assert out.returncode == 0, f"fdl {args!r} failed (rc={out.returncode}):\nstderr:\n{out.stderr}\nstdout:\n{out.stdout}"
    return out.stdout


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, doc: Any) -> None:
    path.write_text(json.dumps(doc), encoding="utf-8")


def file_url(path: Path) -> str:
    return path.resolve().as_uri().rstrip("/") + "/"


def uri_to_path(uri: str) -> Path:
    path = from_file_url(uri)
    assert path is not None, f"expected file:// URI, got {uri!r}"
    return path


def resource(manifest: dict[str, Any], name: str) -> dict[str, Any]:
    for r in manifest["resources"]:
        if r.get("name") == name:
            return r
    raise KeyError(f"resource {name!r} not found in {[r.get('name') for r in manifest['resources']]}")


def profile(site: Path, res: dict[str, Any]) -> dict[str, Any]:
    return read_json(site / res["fdl:profile"]["path"])


def parse_avro_file(path: Path) -> tuple[dict[str, str], list[dict[str, Any]]]:
    raw = path.read_bytes()
    reader = fastavro.reader(io.BytesIO(raw))
    meta = dict(reader.metadata or {})
    entries = list(reader)
    return meta, entries


def local_data(root: Path, commit: str, table: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    commit_dir = root / ".fdl" / "commits" / commit
    package = read_json(commit_dir / "datapackage.json")
    desc = resource(package, table)
    assert "path" not in desc
    assert "fdl:files" not in desc
    meta, entries = parse_avro_file(commit_dir / "catalog" / table / "metadata" / "data.avro")
    schema = json.loads(meta["schema"])
    return schema, entries


def data_manifest(site: Path, commit: str, table: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    meta, entries = parse_avro_file(site / f"catalog/{commit}/{table}/metadata/data.avro")
    schema = json.loads(meta["schema"])
    return schema, entries


def first_key(site: Path, commit: str, table: str) -> str:
    rel_dir = f"catalog/{commit}/{table}"
    doc = read_json(site / rel_dir / "metadata" / "v1.metadata.json")
    loc = doc["location"]
    assert loc.endswith(rel_dir), f"location {loc!r} does not end with {rel_dir!r}"
    base = loc[: -len(rel_dir)]
    _, entries = data_manifest(site, commit, table)
    fp = entries[0]["data_file"]["file_path"]
    assert fp.startswith(base), f"file_path {fp!r} does not start with {base!r}"
    return fp[len(base) :]


def avro_map(pairs: list[dict[str, Any]] | None) -> dict[int, Any]:
    if not pairs:
        return {}
    return {p["key"]: p["value"] for p in pairs}


def field_id_by_name(schema: dict[str, Any], name: str) -> int:
    for f in schema["fields"]:
        if f["name"] == name:
            return int(f["id"])
    raise KeyError(f"field {name!r} not found in schema")


def read_iceberg(site: Path, commit: str, table: str) -> tuple[int, str]:
    meta_path = site / f"catalog/{commit}/{table}/metadata/v1.metadata.json"
    with duckdb.connect() as db:
        db.execute("LOAD iceberg")
        res = db.execute("SELECT * FROM iceberg_scan(?)", [str(meta_path)]).fetchall()
    return len(res), repr(res)


def rows(site: Path, commit: str, table: str) -> int:
    return read_iceberg(site, commit, table)[0]


def project(tmp: Path, *, seed: bool = True) -> Path:
    root = tmp / "ds"
    csv = tmp / "t.csv"
    csv.write_text("a\n1\n", encoding="utf-8")
    fdl(root, ["init"])
    if seed:
        fdl(root, ["table", "add", str(csv)])
    source = root / "datapackage.json"
    doc = read_json(source)
    doc["fdl:publish"] = {"h": {"url": "https://example.com/ds/", "store": "../site"}}
    write_json(source, doc)
    return root


def ducklake(tmp: Path, limit: int, sql: str) -> Path:
    root = project(tmp, seed=False)
    db = duckdb.connect()
    db.execute("LOAD ducklake")
    db.execute(
        f"ATTACH 'ducklake:{root / 'metadata.db'}' AS l "
        f"(DATA_PATH '{root / 'tables'}/', DATA_INLINING_ROW_LIMIT {limit});"
    )
    db.execute(sql)
    db.execute("DETACH l;")
    db.close()
    source = root / "datapackage.json"
    doc = read_json(source)
    doc["fdl:ducklake"] = {"catalog": "metadata.db", "path": "tables/"}
    write_json(source, doc)
    return root


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def copy_tree(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst, dirs_exist_ok=True)


def _start_http_server(handler_cls: type[BaseHTTPRequestHandler]) -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    host, port = server.server_address
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://{host}:{port}"


def start_private_store(root: Path, token: str) -> tuple[ThreadingHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _handle(self, send_body: bool) -> None:
            auth = self.headers.get("Authorization", "")
            if auth.lower() != f"bearer {token}".lower():
                self.send_response(401)
                self.send_header("ETag", '"1"')
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            rel = self.path.lstrip("/")
            target = root / rel
            if target.is_file():
                body = target.read_bytes()
                self.send_response(200)
                self.send_header("ETag", '"1"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if send_body:
                    self.wfile.write(body)
            else:
                self.send_response(404)
                self.send_header("ETag", '"1"')
                self.send_header("Content-Length", "0")
                self.end_headers()

        def do_GET(self) -> None:
            self._handle(True)

        def do_HEAD(self) -> None:
            self._handle(False)

    return _start_http_server(Handler)


def start_private_s3_store(root: Path, token: str) -> tuple[ThreadingHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _handle(self, send_body: bool) -> None:
            sec = self.headers.get("x-amz-security-token", "")
            rel = self.path.lstrip("/")
            target = root / rel
            if sec.lower() == token.lower() and target.is_file():
                body = target.read_bytes()
                self.send_response(200)
                self.send_header("ETag", '"1"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if send_body:
                    self.wfile.write(body)
            else:
                self.send_response(404)
                self.send_header("ETag", '"1"')
                self.send_header("Content-Length", "0")
                self.end_headers()

        def do_GET(self) -> None:
            self._handle(True)

        def do_HEAD(self) -> None:
            self._handle(False)

    return _start_http_server(Handler)


def start_plain_http_store(root: Path) -> tuple[ThreadingHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _handle(self, send_body: bool) -> None:
            rel = self.path.lstrip("/")
            target = root / rel
            if target.is_file():
                body = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if send_body:
                    self.wfile.write(body)
            else:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

        def do_GET(self) -> None:
            self._handle(True)

        def do_HEAD(self) -> None:
            self._handle(False)

    return _start_http_server(Handler)


# ===========================================================================
# Tests from lifecycle.rs (1..20)
# ===========================================================================


def test_01_lifecycle(tmp_path: Path) -> None:
    root = tmp_path / "shop"
    site = tmp_path / "site"
    csv = tmp_path / "sales.csv"
    csv.write_text("id,store,amount\n1,a,1.5\n2,b,2.5\n3,a,3.5\n", encoding="utf-8")

    fdl(root, ["init"])
    fdl(root, ["table", "add", str(csv)])
    source = root / "datapackage.json"
    doc = read_json(source)
    site.mkdir(parents=True, exist_ok=True)
    site = site.resolve()
    doc["fdl:publish"] = {"local": {"url": file_url(site), "store": str(site)}}
    write_json(source, doc)

    first = fdl(root, ["commit", "-m", "Update"]).strip()
    assert fdl(root, ["commit", "-m", "Update"]).strip() == "nothing to commit"
    manifest = read_json(root / ".fdl" / "commits" / first / "datapackage.json")
    assert "fdl:publish" not in manifest, "a commit must not carry host URLs"
    assert "file://" not in (root / ".fdl" / "commits" / first / "datapackage.json").read_text(encoding="utf-8")

    fdl(root, ["push"])
    metadata = site / "catalog" / first / "main.sales" / "metadata" / "v1.metadata.json"
    pushed = read_json(site / f"datapackage-{first}.json")
    assert (site / first_key(site, first, "main.sales")).is_file()
    sales_table = resource(pushed, "main.sales")
    assert sales_table["path"] == [f["path"] for f in sales_table["fdl:files"]]
    before = metadata.read_bytes()
    fdl(root, ["push"])
    assert metadata.read_bytes() == before, "pushing again must not rewrite a commit"
    assert "1.0.0" in fdl(root, ["publish"])
    assert rows(site, first, "main.sales") == 3

    # A new column is a minor version; the old commit stays readable.
    csv.write_text("id,store,amount,staff\n1,a,1.5,x\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    second = fdl(root, ["commit", "-m", "Update"]).strip()
    manifest = read_json(root / ".fdl" / "commits" / second / "datapackage.json")
    assert manifest["fdl:parent"] == first
    fdl(root, ["push"])
    assert "1.1.0" in fdl(root, ["publish"])
    assert rows(site, second, "main.sales") == 1
    assert rows(site, first, "main.sales") == 3

    # Static servers answer a request for a folder with its index.html.
    rest = site / "rest"
    config = read_json(rest / "v1" / "config")
    assert config["overrides"]["prefix"] == second
    for cid in [first, second]:
        for version_prefix in [f"v1/{cid}", f"{cid}/v1"]:
            namespaces = rest / version_prefix / "namespaces"
            assert read_json(namespaces / "index.html")["namespaces"] == [["main"]]
            assert read_json(namespaces / "main" / "index.html")["namespace"] == ["main"]
            assert read_json(namespaces / "main" / "tables" / "index.html")["identifiers"] == [
                {"namespace": ["main"], "name": "sales"}
            ]
            assert read_json(namespaces / "main" / "tables" / "sales")["metadata"] == read_json(
                site / f"catalog/{cid}/main.sales/metadata/v1.metadata.json"
            )

    v1 = read_json(metadata)
    v2 = read_json(site / f"catalog/{second}/main.sales/metadata/v1.metadata.json")
    assert v1["table-uuid"] == v2["table-uuid"]
    for key in ["current-snapshot-id", "last-sequence-number"]:
        assert int(v1[key]) < int(v2[key])
    for ver in [v1, v2]:
        snapshots = ver["snapshots"]
        assert len(snapshots) == 1
        assert snapshots[0]["snapshot-id"] == ver["current-snapshot-id"]
        assert snapshots[0]["sequence-number"] == ver["last-sequence-number"]
        assert "parent-snapshot-id" not in snapshots[0]

    source_doc = read_json(source)
    source_doc["fdl:publish"]["mirror"] = {"url": "https://example.org/other/", "store": "../mirror"}
    write_json(source, source_doc)
    fdl(root, ["push", "--to", "mirror", first])
    mirror_site = tmp_path / "mirror"
    mirror = read_json(mirror_site / f"catalog/{first}/main.sales/metadata/v1.metadata.json")
    assert mirror["location"] != v1["location"]
    assert first_key(site, first, "main.sales") == first_key(mirror_site, first, "main.sales")
    assert pushed == read_json(mirror_site / f"datapackage-{first}.json")
    assert mirror["properties"] == v1["properties"]
    for key in ["table-uuid", "current-snapshot-id", "last-sequence-number"]:
        assert mirror[key] == v1[key]

    vlist = read_json(site / "datapackage.json")
    versions = [r["fdl:version"] for r in vlist["resources"]]
    assert versions == ["1.0.0", "1.1.0"]
    assert vlist["resources"][1]["fdl:catalog"] == f"catalog/{second}/"


def test_02_push_preserves_source_column_names_in_qualified_local_metadata(tmp_path: Path) -> None:
    root = project(tmp_path)
    csv = tmp_path / "t.csv"
    csv.write_text("Code,金額\n1,20\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    fdl(root, ["check"])
    cid = fdl(root, ["commit", "-m", "Update"]).strip()
    fdl(root, ["push"])
    catalog = tmp_path / f"site/catalog/{cid}"
    assert not (catalog / "t").exists()
    metadata = read_json(catalog / "main.t/metadata/v1.metadata.json")
    fields = metadata["schemas"][0]["fields"]
    assert fields[0]["name"] == "Code"
    assert fields[1]["name"] == "金額"


def test_03_publish_pushes_first(tmp_path: Path) -> None:
    root = project(tmp_path)
    fdl(root, ["commit", "-m", "Update"])
    assert run(root, ["push", "../x"]).returncode != 0
    out = fdl(root, ["publish"])
    assert "pushed" in out and "as 1.0.0" in out, out
    assert "pushed" not in fdl(root, ["publish"])


def test_04_hosts_and_tables_are_edited_with_commands(tmp_path: Path) -> None:
    root = tmp_path / "ds"

    def err(args: list[str]) -> str:
        out = run(root, args)
        assert out.returncode != 0, f"expected failure for {args!r}"
        return out.stderr

    fdl(root, ["init"])
    assert "fdl host add" in err(["log"])
    host_args = ["host", "add", "../site"]
    fdl(root, host_args)
    assert "already" in err(host_args)
    assert "folder" in err(["host", "add", "ftp://x", "--name", "x"])
    assert "--url" in err(["host", "add", "s3://b/x/", "--name", "x"])
    assert fdl(root, ["host", "list"]) == "default\thttp://localhost:8000/\t../site\n"

    # 番号,名 in Shift_JIS.
    csv = tmp_path / "t.csv"
    csv.write_bytes(b"\x94\xd4\x8d\x86,\x96\xbc\n1,a\n")
    said = err(["table", "add", str(csv)])
    assert "--encoding" in said and len(said.splitlines()) == 1, said
    assert "nope" in err(["table", "add", str(csv), "--encoding", "nope"])
    fdl(root, ["table", "add", str(csv), "--encoding", "shift_jis"])
    doc = read_json(root / "datapackage.json")
    assert doc["resources"] == []
    empty = tmp_path / "e.csv"
    empty.write_text("", encoding="utf-8")
    assert "is empty" in err(["table", "add", str(empty)])

    out = run(root, ["commit"])
    assert "first commit: 1 table" in out.stderr
    schema, _ = local_data(root, out.stdout.strip(), "main.t")
    assert schema["fields"][0]["name"] == "番号"
    fdl(root, ["table", "add", str(csv), "--encoding", "shift_jis", "--name", "u"])
    out = run(root, ["commit"])
    assert "minor  main.u: table added" in out.stderr
    assert len(out.stdout) == 37
    fdl(root, ["table", "remove", "u"])
    assert "no table u" in err(["table", "remove", "u"])

    # No hash for the new data can be recovered from the parent commit.
    csv.write_text("番号,名\n2,b\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    shutil.rmtree(root / "tables")
    out = run(root, ["check"])
    assert out.returncode == 0
    assert "1 data files are not here" in out.stderr
    assert "missing file" in err(["commit"])


def test_05_dropped_column_ids_are_not_reused(tmp_path: Path) -> None:
    root = tmp_path / "ds"
    csv = tmp_path / "t.csv"
    fdl(root, ["init"])
    for header in ["a,b\n1,2\n", "a\n1\n", "a,c\n1,2\n"]:
        csv.write_text(header, encoding="utf-8")
        fdl(root, ["table", "add", str(csv), "--name", "t"])
    cid = fdl(root, ["commit"]).strip()
    schema, _ = local_data(root, cid, "main.t")
    ids = [(f["name"], f["id"]) for f in schema["fields"]]
    assert ids == [("a", 1), ("c", 3)]


def test_06_mismatched_files_block_push_and_publish(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    cid = fdl(root, ["commit", "-m", "Update"]).strip()
    manifest = site / f"datapackage-{cid}.json"
    _, entries = local_data(root, cid, "main.t")
    rel_path = from_file_url(entries[0]["data_file"]["file_path"]).relative_to(root.resolve())
    data = site / rel_path
    data.parent.mkdir(parents=True, exist_ok=True)

    # Corruption with the same byte length must still fail the hash check.
    raw = bytearray((root / rel_path).read_bytes())
    raw[0] ^= 1
    data.write_bytes(bytes(raw))
    assert run(root, ["push"]).returncode != 0
    assert data.read_bytes() == bytes(raw)
    assert not manifest.exists()

    # A matching file on the host can be used without a local copy.
    shutil.copy2(root / rel_path, data)
    (root / rel_path).unlink()
    fdl(root, ["push"])
    # Keep the JSON valid and change only the hash.
    changed = manifest.read_bytes() + b" "
    manifest.write_bytes(changed)
    for command in ["push", "publish"]:
        assert run(root, [command]).returncode != 0
        assert manifest.read_bytes() == changed
    assert not (site / "datapackage.json").exists()


def test_07_concurrent_publish_lists_and_records_both_versions(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    vlist_path = site / "datapackage.json"
    source = root / "datapackage.json"
    doc = read_json(source)

    def push_with_title(title: str) -> str:
        doc["title"] = title
        write_json(source, doc)
        cid = fdl(root, ["commit", "-m", "Update"]).strip()
        fdl(root, ["push"])
        return cid

    a = push_with_title("A")
    b = push_with_title("B")
    barrier = threading.Barrier(2)

    def publish_id(cid: str) -> None:
        barrier.wait()
        fdl(root, ["publish", cid])

    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(publish_id, cid) for cid in (a, b)]
        for f in futs:
            f.result()

    before = vlist_path.read_bytes()
    current = read_json(vlist_path)
    entries = current["resources"]
    assert len(entries) == 2
    for cid in [a, b]:
        assert any(e["fdl:commit"] == cid for e in entries)
        fdl(root, ["publish", cid])
    assert vlist_path.read_bytes() == before
    assert entries[0]["fdl:version"] == "1.0.0"
    assert entries[1]["fdl:version"] == "1.1.0"

    for entry in entries:
        number = entry["fdl:version"]
        record = read_json(site / f"releases/{number}.json")
        assert record == entry

    c = push_with_title("C")
    fdl(root, ["publish", c])
    latest = read_json(vlist_path)
    assert latest["resources"][2]["fdl:commit"] == c
    assert latest["resources"][2]["fdl:version"] == "1.2.0"


def test_08_the_version_list_is_made_again_from_the_records(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    vlist_path = site / "datapackage.json"
    csv = tmp_path / "daily.csv"

    def commit_val(value: str) -> None:
        csv.write_text(f"day\n{value}\n", encoding="utf-8")
        fdl(root, ["table", "add", str(csv)])
        fdl(root, ["commit", "-m", value])
        fdl(root, ["push"])

    for value in ["one", "two", "three"]:
        commit_val(value)
        fdl(root, ["publish"])

    # Those who only publish may not be allowed to list files.
    releases_dir = site / "releases"
    os.chmod(releases_dir, 0o300)
    try:
        commit_val("four")
        fdl(root, ["publish"])
        if os.name == "posix":
            assert run(root, ["repair"]).returncode != 0
    finally:
        os.chmod(releases_dir, 0o700)

    def get_list() -> dict[str, Any]:
        return read_json(vlist_path)

    cid0 = get_list()["resources"][0]["fdl:commit"]
    manifest_path = site / f"datapackage-{cid0}.json"
    manifest_bytes = manifest_path.read_bytes()
    data = site / first_key(site, cid0, "main.daily")
    fdl(root, ["expire", "1.0.0", "1.0.1", "1.0.2", "--yes"])
    whole = get_list()
    whole["title"] = "Written by hand"
    write_json(vlist_path, whole)

    def repair() -> str:
        return fdl(root, ["repair"])

    assert "is complete" in repair()

    def release_names() -> set[str]:
        return {p.name for p in releases_dir.iterdir()}

    recorded = release_names()
    assert len(recorded) == 7, recorded
    shutil.rmtree(releases_dir)
    assert "is complete" in repair()
    assert release_names() == recorded

    def refused(args: list[str]) -> None:
        out = run(root, args)
        assert out.returncode != 0, f"expected failure for {args!r}"
        assert "fdl repair" in out.stderr, f"{args!r}: {out.stderr}"

    # Versions and marks come back, and the rest of the list stays.
    damaged = json.loads(json.dumps(whole))
    damaged["resources"].pop()
    damaged["resources"][1].pop("fdl:expired", None)
    write_json(vlist_path, damaged)
    refused(["publish"])
    refused(["push"])
    refused(["expire", "1.0.2", "--yes"])
    assert "4 versions" in repair()
    fdl(root, ["expire", "1.0.1", "--yes", "--resume"])
    assert get_list() == whole

    # Only newest version lost
    damaged = json.loads(json.dumps(whole))
    damaged["resources"].pop()
    write_json(vlist_path, damaged)
    refused(["push"])
    refused(["publish"])

    # Only mark lost
    damaged = json.loads(json.dumps(whole))
    damaged["resources"][2].pop("fdl:expired", None)
    write_json(vlist_path, damaged)
    refused(["push"])
    refused(["publish"])

    # Entry without fdl:commit does not cost the title
    damaged = json.loads(json.dumps(whole))
    damaged["resources"][0].pop("fdl:commit", None)
    write_json(vlist_path, damaged)
    shown = repair()
    assert "fdl expire 1.0.0 --resume" in shown, shown
    assert get_list()["title"] == "Written by hand"
    fdl(root, ["expire", "1.0.0", "--yes", "--resume"])
    assert get_list() == whole

    # Next publication adds records that interrupted ones left out.
    for number in ["1.0.2", "1.0.3"]:
        (releases_dir / f"{number}.json").unlink()
    head = (root / ".fdl/HEAD").read_text(encoding="utf-8").strip()
    fdl(root, ["publish", head])
    assert release_names() == recorded

    # Without the list, a number is not given twice.
    whole.pop("title", None)
    for broken in [None, "{"]:
        commit_val("five" if broken is None else "six")
        if broken is None:
            vlist_path.unlink()
        else:
            vlist_path.write_text(broken, encoding="utf-8")
        refused(["publish"])
        assert not data.exists()
        manifest_path.write_bytes(manifest_bytes)
        assert "4 versions" in repair()
        assert manifest_path.exists()
        assert "--resume" in repair()
        fdl(root, ["expire", "1.0.0", "1.0.1", "1.0.2", "--yes", "--resume"])
        assert get_list() == whole
        assert not data.exists()
        assert not manifest_path.exists()

    commit_val("seven")
    assert "1.0.4" in fdl(root, ["publish"])


def test_09_check_reports_all_invalid_identifiers_and_blocks_commit(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = root / "datapackage.json"
    doc = read_json(path)
    doc["resources"] = [{"name": "Upper.bad-table", "columns": [{"name": "3d"}]}]
    write_json(path, doc)
    result = run(root, ["check"])
    assert result.returncode != 0
    for expected in ["invalid schema name", "invalid table name", "Upper", "bad-table"]:
        assert expected in result.stderr, result.stderr
    assert run(root, ["commit", "-m", "Update"]).returncode != 0
    assert not (root / ".fdl/HEAD").exists()
    csv = tmp_path / "columns.csv"
    csv.write_text("3d\n1\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv), "--name", "_one.t2"])
    doc["resources"][0]["name"] = "_one.t2"
    write_json(path, doc)
    fdl(root, ["check"])


def test_10_data_and_delete_files_follow_the_commit_sequence(tmp_path: Path) -> None:
    root = ducklake(
        tmp_path,
        0,
        "CREATE TABLE l.main.t AS SELECT range AS a FROM range(10); DELETE FROM l.main.t WHERE a = 0",
    )
    cid = fdl(root, ["commit", "-m", "Update"]).strip()
    fdl(root, ["push"])
    meta_dir = tmp_path / f"site/catalog/{cid}/main.t/metadata"
    metadata_path = meta_dir / "v1.metadata.json"
    doc = read_json(metadata_path)
    seq = int(doc["last-sequence-number"])
    assert seq > 1
    _, list_entries = parse_avro_file(meta_dir / "snap-1.avro")
    assert len(list_entries) == 2
    for item in list_entries:
        assert item["sequence_number"] == seq
        assert item["min_sequence_number"] == seq
        assert item["added_snapshot_id"] == seq
        fname = item["manifest_path"].rsplit("/", 1)[-1]
        _, entries = parse_avro_file(meta_dir / fname)
        assert len(entries) == 1
        assert entries[0]["sequence_number"] == seq
        assert entries[0]["snapshot_id"] == seq

    doc["current-snapshot-id"] = 1
    write_json(metadata_path, doc)
    out = run(root, ["push"])
    assert out.returncode != 0
    assert "conflicting Iceberg metadata" in out.stderr


def test_11_table_uuid_follows_the_dataset_id_not_its_name(tmp_path: Path) -> None:
    def uuid_of(sub: str, name: str, ds_id: str) -> str:
        base = tmp_path / sub
        base.mkdir()
        root = project(base)
        source = root / "datapackage.json"
        doc = read_json(source)
        doc["name"] = name
        doc["id"] = ds_id
        write_json(source, doc)
        cid = fdl(root, ["commit", "-m", "Update"]).strip()
        fdl(root, ["push"])
        meta = base / f"site/catalog/{cid}/main.t/metadata/v1.metadata.json"
        return read_json(meta)["table-uuid"]

    a = "01900000-0000-7000-8000-000000000001"
    b = "01900000-0000-7000-8000-000000000002"
    assert uuid_of("u1", "one", a) == uuid_of("u2", "two", a)
    assert uuid_of("u3", "one", a) != uuid_of("u4", "one", b)


def test_12_commit_requires_a_dataset_id(tmp_path: Path) -> None:
    root = project(tmp_path)
    source = root / "datapackage.json"
    doc = read_json(source)
    assert isinstance(doc.get("id"), str)
    doc.pop("id")
    write_json(source, doc)
    result = run(root, ["commit", "-m", "Update"])
    assert result.returncode != 0
    assert '"id"' in result.stderr


def test_13_geometry_preserves_field_ids_and_manifest_schema(tmp_path: Path) -> None:
    root = ducklake(
        tmp_path,
        0,
        "CREATE TABLE l.main.t(a INTEGER, shape GEOMETRY, payload BLOB);"
        "ALTER TABLE l.main.t DROP a;"
        "INSERT INTO l.main.t VALUES ('POINT (1 2)'::GEOMETRY, 'abc'::BLOB), ('POINT (3 4)'::GEOMETRY, 'def'::BLOB);"
        "DELETE FROM l.main.t WHERE payload = 'abc'::BLOB",
    )
    cid = fdl(root, ["commit", "-m", "Update"]).strip()
    fdl(root, ["push"])
    meta_dir = tmp_path / f"site/catalog/{cid}/main.t/metadata"
    metadata = read_json(meta_dir / "v1.metadata.json")
    schema = metadata["schemas"][0]
    assert metadata["last-column-id"] == 3
    assert schema["fields"][0]["id"] == 2
    assert schema["fields"][0]["type"] == "geometry(OGC:CRS84)"
    assert schema["fields"][1]["type"] == "binary"
    _, list_entries = parse_avro_file(meta_dir / "snap-1.avro")
    assert len(list_entries) == 2
    for fname, entry in zip(["data.avro", "deletes.avro"], list_entries):
        raw = (meta_dir / fname).read_bytes()
        meta, entries = parse_avro_file(meta_dir / fname)
        assert json.loads(meta["schema"]) == schema
        assert len(entries) >= 1
        assert entry["manifest_length"] == len(raw)


def test_14_a_geometry_table_without_rows_is_pushed(tmp_path: Path) -> None:
    root = ducklake(tmp_path, 0, "CREATE TABLE l.g (id INTEGER, shape GEOMETRY)")
    cid = fdl(root, ["commit", "-m", "Update"]).strip()
    fdl(root, ["push"])
    metadata = read_json(tmp_path / f"site/catalog/{cid}/main.g/metadata/v1.metadata.json")
    shape = metadata["schemas"][0]["fields"][1]
    assert shape["type"] == "geometry(OGC:CRS84)"


def test_15_a_geometry_column_that_no_file_has_blocks_commit(tmp_path: Path) -> None:
    root = ducklake(
        tmp_path,
        0,
        "CREATE TABLE l.g (id INTEGER); INSERT INTO l.g VALUES (1);"
        "ALTER TABLE l.g ADD COLUMN shape GEOMETRY",
    )
    commit = run(root, ["commit", "-m", "Update"])
    assert commit.returncode != 0
    assert "cannot determine CRS" in commit.stderr, commit.stderr
    assert not (root / ".fdl/HEAD").exists()


def test_16_conflicting_geometry_files_block_commit(tmp_path: Path) -> None:
    root = ducklake(tmp_path, 0, "CREATE TABLE l.t (a GEOMETRY);"
                    "INSERT INTO l.t VALUES ('POINT (1 2)'); INSERT INTO l.t VALUES ('POINT (3 4)')")
    with duckdb.connect(str(root / "metadata.db")) as db:
        db.execute("LOAD spatial")
        files = list((root / "tables/main/t").glob("*.parquet"))
        assert len(files) == 2
        for path, crs in zip(files, ("EPSG:4612", "EPSG:4326")):
            db.execute(
                f"COPY (SELECT 'POINT (1 2)'::GEOMETRY('{crs}') AS a) "
                f"TO '{path}' (FORMAT PARQUET, FIELD_IDS {{a: 1}}, GEOPARQUET_VERSION 'V2')"
            )
            db.execute("UPDATE ducklake_data_file SET file_size_bytes=? WHERE path=?", [path.stat().st_size, path.name])
    out = run(root, ["commit", "-m", "Update"])
    assert out.returncode != 0 and "conflicting CRS" in out.stderr, out.stderr
    assert not (root / ".fdl/HEAD").exists()
    assert not (tmp_path / "site/datapackage.json").exists()


def test_17_commits_record_author_message_and_source_commit(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    source = root / "datapackage.json"
    doc = read_json(source)
    doc["fdl:publish"] = {"local": {"url": "http://localhost/", "store": str(site)}}
    write_json(source, doc)

    def git(args: list[str]) -> str:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, encoding="utf-8", check=True)
        return out.stdout.strip()

    def command(name: str | None, email: str | None, args: list[str]) -> subprocess.CompletedProcess[str]:
        extra = {
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_CEILING_DIRECTORIES": str(tmp_path),
        }
        if name is not None:
            extra["FDL_AUTHOR_NAME"] = name
        if email is not None:
            extra["FDL_AUTHOR_EMAIL"] = email
        return run(
            root,
            args,
            env_remove=["FDL_AUTHOR_NAME", "FDL_AUTHOR_EMAIL"],
            env_extra=extra,
            stdin_devnull=True,
        )

    out = command(None, None, ["commit", "-m", "x"])
    assert out.returncode != 0
    assert "FDL_AUTHOR_NAME" in out.stderr, out.stderr
    assert not (root / ".fdl/HEAD").exists()

    # Outside Git there is no source commit.
    out = command("Aoi", "aoi@example.com", ["commit", "-m", "First tables", "-m", "Built-From: abc"])
    assert out.returncode == 0, out.stderr
    first = out.stdout.strip()
    m = read_json(root / f".fdl/commits/{first}/datapackage.json")
    assert m["fdl:author"] == {"name": "Aoi", "email": "aoi@example.com"}
    assert m["fdl:message"] == "First tables\n\nBuilt-From: abc"
    assert "fdl:gitHead" not in m

    fdl(root, ["push"])
    fdl(root, ["publish"])
    entry = read_json(site / "datapackage.json")["resources"][0]
    for key in ["created", "fdl:author", "fdl:message"]:
        assert entry[key] == m[key], key
    assert entry["fdl:published"] >= entry["created"]

    # A new author, message or source commit alone is not a change.
    git(["init", "-q"])
    git(["config", "user.name", "Ren"])
    git(["config", "user.email", "ren@example.com"])
    git(["commit", "-q", "--allow-empty", "-m", "source"])
    out = command(None, None, ["commit"])
    assert out.stdout.strip() == "nothing to commit"

    csv = tmp_path / "more.csv"
    csv.write_text("a\n1\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    out = command(None, None, ["commit"])
    assert out.returncode == 0, out.stderr
    m2 = read_json(root / f".fdl/commits/{out.stdout.strip()}/datapackage.json")
    assert "fdl:message" not in m2
    assert m2["fdl:author"] == {"name": "Ren"}
    assert m2["fdl:gitHead"] == git(["rev-parse", "HEAD"])


def test_18_commits_without_authorship_stay_valid(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    cid = fdl(root, ["commit", "-m", "Update"]).strip()
    path = root / f".fdl/commits/{cid}/datapackage.json"
    old = read_json(path)
    for key in ["fdl:author", "fdl:message", "fdl:gitHead"]:
        old.pop(key, None)
    write_json(path, old)
    assert fdl(root, ["commit"]).strip() == "nothing to commit"
    fdl(root, ["push"])
    fdl(root, ["publish"])
    entry = read_json(site / "datapackage.json")["resources"][0]
    assert entry["created"] == old["created"]
    assert "fdl:author" not in entry and "fdl:message" not in entry


def test_19_profiles_summarize_tables_and_are_shared_between_commits(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    db = duckdb.connect()
    file = tmp_path / "kinds.parquet"

    def import_sql(sql: str) -> None:
        db.execute(f"COPY ({sql}) TO '{file}' (FORMAT PARQUET, OVERWRITE)")
        fdl(root, ["table", "add", str(file)])

    import_sql(
        "SELECT i::INTEGER AS i, CASE i WHEN 0 THEN 'nan'::DOUBLE WHEN 1 THEN NULL ELSE i END AS f,"
        " 'v' || i AS code, CASE WHEN i % 3 = 0 THEN 'a' ELSE 'b' END AS \"区 分\","
        " DATE '2026-01-01' + i::INTEGER AS d, TIME '01:02:03' AS t, i < 5 AS b,"
        " (i / 4)::DECIMAL(9, 2) AS m, 'x'::BLOB AS bin"
        " FROM range(3000) r(i)"
    )
    first = fdl(root, ["commit", "-m", "Update"]).strip()
    fdl(root, ["push"])
    m = read_json(site / f"datapackage-{first}.json")
    p = profile(site, resource(m, "main.kinds"))
    assert p["rows"] == 3000

    def col(name: str) -> dict[str, Any]:
        return next(c for c in p["columns"] if c["name"] == name)

    ci = col("i")
    assert (ci["type"], ci["null_count"]) == ("int", 0)
    assert (ci["min"], ci["max"]) == (0.0, 2999.0)
    assert len(ci["histogram"]) == 20
    assert sum(b["count"] for b in ci["histogram"]) == 3000
    assert col("code")["distinct_count"] == 3000
    assert len(col("code")["values"]) == 10
    assert col("区 分")["values"] == [{"value": "b", "count": 2000}, {"value": "a", "count": 1000}]
    cf = col("f")
    assert (cf["null_count"], cf["min"]) == (1, 2.0)
    assert (col("d")["min"], col("d")["span_days"]) == ("2026-01-01", 2999)
    assert "span_days" not in col("t")
    assert (col("b")["true_count"], col("b")["false_count"]) == (5, 2995)
    assert col("m")["max"] == 749.75
    assert col("bin") == {"name": "bin", "type": "binary", "null_count": 0}
    head = p["head"]
    assert len(head) == 10
    assert (head[0]["f"], head[3]["区 分"]) == (None, "a")
    assert "bin" not in head[0]

    # Only changed table gets a new profile.
    kept = resource(m, "main.t")["fdl:profile"]
    shutil.rmtree(root / ".fdl/profiles")
    import_sql("SELECT 1::INTEGER AS i")
    second = fdl(root, ["commit", "-m", "Update"]).strip()
    assert len(list((root / ".fdl/profiles").iterdir())) == 1
    fdl(root, ["push"])
    m2 = read_json(site / f"datapackage-{second}.json")
    assert resource(m2, "main.t")["fdl:profile"] == kept
    assert profile(site, resource(m2, "main.kinds"))["rows"] == 1

    # A hidden table has no profile.
    (root / "kinds.fdl.yml").write_text("table: main.kinds\nhidden: true\n", encoding="utf-8")
    third = fdl(root, ["commit", "-m", "Update"]).strip()
    fdl(root, ["push"])
    m3 = read_json(site / f"datapackage-{third}.json")
    assert "fdl:profile" not in resource(m3, "main.kinds")
    db.close()


def test_20_ducklake_profiles_leave_out_deleted_rows_and_sample_shapes(tmp_path: Path) -> None:
    root = project(tmp_path, seed=False)
    site = tmp_path / "site"
    with duckdb.connect() as db:
        db.execute("LOAD ducklake; LOAD spatial;")
        db.execute(
            f"ATTACH 'ducklake:{root / 'metadata.db'}' AS l (DATA_PATH '{root / 'tables'}/', DATA_INLINING_ROW_LIMIT 0);"
            "CREATE TABLE l.p (i INTEGER, j JSON, g GEOMETRY);"
            "INSERT INTO l.p SELECT i, '{}', ST_Point(i, 2 * i) FROM range(100) r(i);"
            "DELETE FROM l.p WHERE i >= 40;"
            "INSERT INTO l.p VALUES (7, NULL, NULL);"
            "DETACH l;"
            f"ATTACH '{root / 'metadata.db'}' AS m;"
            "UPDATE m.ducklake_metadata SET value = 'tables/' WHERE key = 'data_path';"
            "DETACH m;"
        )
    source = root / "datapackage.json"
    doc = read_json(source)
    doc["fdl:ducklake"] = {"catalog": "metadata.db", "path": "tables/"}
    write_json(source, doc)
    cid = fdl(root, ["commit", "-m", "Update"]).strip()
    fdl(root, ["push"])
    m = read_json(site / f"datapackage-{cid}.json")
    p = profile(site, resource(m, "main.p"))
    assert p["rows"] == 41
    assert p["columns"][0]["max"] == 39.0
    assert p["columns"][1] == {"name": "j", "type": "string", "null_count": 1}
    assert p["head"][0] == {"i": 0}
    g = p["geometry"]
    assert (g["column"], g["count"], g["types"]) == ("g", 40, ["POINT"])
    assert [float(v) for v in g["bbox"]] == [0.0, 0.0, 39.0, 78.0]
    shapes = g["sample"]["features"]
    assert len(shapes) == 40
    assert shapes[0]["geometry"]["type"] == "Point"

    # Deleting rows changes the profile though the data files stay.
    with duckdb.connect() as db:
        db.execute("LOAD ducklake;")
        db.execute(
            f"ATTACH 'ducklake:{root / 'metadata.db'}' AS l "
            f"(DATA_PATH '{root / 'tables'}/', OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0);"
            "DELETE FROM l.p WHERE i < 10; DETACH l;"
        )
    cid2 = fdl(root, ["commit", "-m", "Update"]).strip()
    fdl(root, ["push"])
    m2 = read_json(site / f"datapackage-{cid2}.json")
    assert profile(site, resource(m2, "main.p"))["rows"] == 30


# ===========================================================================
# Tests from lifecycle.rs (21..45)
# ===========================================================================


def test_21_profiles_keep_every_digit_and_an_unreadable_table_is_committed_without_one(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    file = tmp_path / "digits.parquet"
    with duckdb.connect() as db:
        db.execute(
            f"COPY (SELECT 22.878154609952578::DOUBLE + 1.1 * i AS v, 92008.64::DOUBLE AS same,"
            f" NULL::BOOLEAN AS b FROM range(50) r(i)) TO '{file}' (FORMAT PARQUET)"
        )
    fdl(root, ["table", "add", str(file)])
    cid = fdl(root, ["commit", "-m", "Update"]).strip()
    fdl(root, ["push"])
    m = read_json(site / f"datapackage-{cid}.json")
    p = profile(site, resource(m, "main.digits"))
    v = p["columns"][0]
    assert v["min"] == 22.878154609952578
    assert p["head"][0]["v"] == 22.878154609952578
    assert v["histogram"][0]["start"] == v["min"]
    assert p["columns"][1]["histogram"] == [{"start": 92008.64, "end": 92009.64, "count": 50}]
    b = p["columns"][2]
    assert (b["true_count"], b["null_count"]) == (0, 50)

    # A new, unreadable Parquet file prevents profiling. Do not alter a committed file.
    with duckdb.connect() as db:
        db.execute(f"ATTACH 'ducklake:{root / '.fdl/metadata.db'}' AS l (DATA_INLINING_ROW_LIMIT 0)")
        db.execute("INSERT INTO l.digits VALUES (42, 12, NULL)")
    old = first_key(site, cid, "main.digits")
    new_file, = set((root / "tables/main/digits").glob("*.parquet")) - {root / old}
    new_file.write_bytes(bytes(new_file.stat().st_size))
    out = run(root, ["commit", "-m", "Update"])
    assert out.returncode == 0
    assert "no profile for table main.digits" in out.stderr


def test_22_nested_columns_become_iceberg_structs_maps_and_lists(tmp_path: Path) -> None:
    root = ducklake(
        tmp_path,
        0,
        "CREATE TABLE l.n (id INTEGER, box STRUCT(x DOUBLE, y DOUBLE),"
        " tags MAP(VARCHAR, INTEGER),"
        " deep STRUCT(name VARCHAR, parts STRUCT(k VARCHAR, ns BIGINT[])[])[]);"
        "INSERT INTO l.n VALUES"
        " (1, {'x': 1.5, 'y': 2.5}, MAP {'a': 1, 'b': 2},"
        "  [{'name': 'p', 'parts': [{'k': 'q', 'ns': [7, 8]}]}]),"
        " (2, NULL, NULL, NULL)",
    )
    site = tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    site = site.resolve()
    source = root / "datapackage.json"
    doc = read_json(source)
    doc["fdl:publish"]["h"]["url"] = file_url(site)
    write_json(source, doc)
    cid = fdl(root, ["commit", "-m", "Update"]).strip()
    fdl(root, ["push"])
    m = read_json(site / f"datapackage-{cid}.json")
    fields = resource(m, "main.n")["schema"]["fields"]
    assert (fields[1]["type"], fields[1]["fdl:type"]) == ("object", "struct")
    assert (fields[2]["type"], fields[3]["type"]) == ("object", "array")

    num_rows, shown = read_iceberg(site, cid, "main.n")
    assert num_rows == 2
    for value in ["1.5", "2.5", "'a'", "'b'", "'p'", "'q'", "7", "8"]:
        assert value in shown, f"{value}: {shown}"


def test_23_ducklake_content_missing_from_the_files_is_refused(tmp_path: Path) -> None:
    cases: list[tuple[int, str, str | None]] = [
        (10, "CREATE TABLE l.x AS SELECT 1 AS i", "inlined"),
        (
            10,
            "CREATE TABLE l.x AS SELECT range AS i FROM range(100); DELETE FROM l.x WHERE i < 3",
            "inlined",
        ),
        (10, "CREATE TABLE l.x AS SELECT range AS i FROM range(100)", None),
        (0, "CREATE TABLE l.x AS SELECT 1::HUGEINT AS i", "BIGINT or DECIMAL"),
        (
            0,
            "CREATE TABLE l.x AS SELECT 1 AS i; ALTER TABLE l.x ADD COLUMN c VARCHAR DEFAULT 'new'",
            'column "c" of table main.x was added with a default value',
        ),
        (
            0,
            "CREATE TABLE l.x AS SELECT 1 AS i; ALTER TABLE l.x ADD COLUMN c VARCHAR DEFAULT 'NULL'",
            "was added with a default value",
        ),
        (
            0,
            "CREATE TABLE l.x (i INTEGER); BEGIN; INSERT INTO l.x VALUES (1);"
            " ALTER TABLE l.x ADD COLUMN c VARCHAR DEFAULT 'new'; COMMIT",
            "was added with a default value",
        ),
        (
            0,
            "CREATE TABLE l.x AS SELECT range AS i FROM range(100);"
            " ALTER TABLE l.x ADD COLUMN c VARCHAR DEFAULT 'new'; DELETE FROM l.x WHERE i < 99;"
            " CALL ducklake_rewrite_data_files('l')",
            "was added with a default value",
        ),
        (
            0,
            "CREATE TABLE l.x AS SELECT 1 AS i; ALTER TABLE l.x ADD COLUMN c VARCHAR DEFAULT 'new';"
            " CREATE OR REPLACE TABLE l.x AS FROM l.x",
            None,
        ),
        (
            0,
            "CREATE TABLE l.x (i INTEGER, c VARCHAR DEFAULT 'new'); INSERT INTO l.x (i) VALUES (1);"
            " ALTER TABLE l.x RENAME c TO d; ALTER TABLE l.x ADD COLUMN e VARCHAR",
            None,
        ),
    ]
    for idx, (limit, sql, reason) in enumerate(cases):
        sub = tmp_path / f"case_{idx}"
        sub.mkdir()
        root = ducklake(sub, limit, sql)
        out = run(root, ["commit", "-m", "Update"])
        if reason is not None:
            assert out.returncode != 0 and reason in out.stderr, f"{sql}: {out.stderr}"
        else:
            assert out.returncode == 0, f"{sql}: {out.stderr}"


def test_24_readers_find_the_columns_after_a_dropped_one(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    csv = tmp_path / "d.csv"
    for text in ["a,b\n1,2\n", "a\n1\n", "a,c\n1,77\n"]:
        csv.write_text(text, encoding="utf-8")
        fdl(root, ["table", "add", str(csv)])
    cid = fdl(root, ["commit", "-m", "Update"]).strip()
    fdl(root, ["push"])
    metadata = read_json(site / f"catalog/{cid}/main.d/metadata/v1.metadata.json")
    ids = [int(f["id"]) for f in metadata["schemas"][0]["fields"]]
    assert ids == [1, 3]
    assert metadata["last-column-id"] == 3


def test_25_inlined_rows_are_found_in_older_catalogs(tmp_path: Path) -> None:
    for idx, (n_rows, accepted) in enumerate([(100, True), (5, False)]):
        sub = tmp_path / f"case_{idx}"
        sub.mkdir()
        sql = f"CREATE TABLE l.x AS SELECT range AS i FROM range({n_rows})"
        root = ducklake(sub, 10, sql)
        with duckdb.connect(str(root / "metadata.db")) as db:
            table_name = db.execute("SELECT table_name FROM ducklake_inlined_data_tables").fetchone()[0]
            db.execute(f"ALTER TABLE {table_name} RENAME _ducklake_end_snapshot TO end_snapshot")
        out = run(root, ["commit", "-m", "Update"])
        assert (out.returncode == 0) == accepted, out.stderr
        assert accepted or "inlined" in out.stderr, out.stderr


def test_26_versions_are_compared_and_restored(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    source = root / "datapackage.json"
    doc = read_json(source)
    doc["fdl:publish"]["h"]["url"] = file_url(site)
    write_json(source, doc)
    csv = tmp_path / "v.csv"

    def vlist() -> list[dict[str, Any]]:
        return read_json(site / "datapackage.json")["resources"]

    def manifest(cid: str) -> dict[str, Any]:
        return read_json(site / f"datapackage-{cid}.json")

    def refused(args: list[str]) -> str:
        out = run(root, args)
        assert out.returncode != 0, f"expected failure for {args!r}"
        return out.stderr

    def release() -> str:
        fdl(root, ["push"])
        out = fdl(root, ["publish"])
        return out.strip().rsplit(" ", 1)[-1]

    def add(content: str) -> str:
        csv.write_text(content, encoding="utf-8")
        fdl(root, ["table", "add", str(csv)])
        return fdl(root, ["commit"]).strip()

    def describe(title: str, column: str) -> str:
        d = read_json(source)
        d["title"] = title
        d["resources"] = [{"name": "main.v", "description": title,
                           "columns": [{"name": column, "title": title}]}]
        write_json(source, d)
        return fdl(root, ["commit"]).strip()

    good = add("a,b\n1,2\n")
    assert release() == "1.0.0"
    add("a,b\n1,2\n3,4\n")
    assert release() == "1.0.1"
    describe("Values", "a")
    assert release() == "1.1.0"
    bad = add("a\n9\n")
    assert "major  main.v.b: column removed" in fdl(root, ["diff", "latest", bad])
    assert release() == "2.0.0"
    assert fdl(root, ["diff", "1.0.0", "1.0.0"]).strip() == "no difference"
    assert fdl(root, ["diff", "1.0.0", "1.0.1"]).strip() == "patch  main.v: data changed, 1 to 2 rows"
    assert fdl(root, ["diff", "1.0.1", "1.1.0"]).splitlines() == [
        "minor  dataset: title changed",
        "minor  main.v.a: title changed",
        "minor  main.v: description changed",
    ]
    assert "no version 9.0.0" in refused(["diff", "1.0.0", "9.0.0"])

    refused(["restore", "1.0.0"])
    assert "say why" in refused(["restore", "1.0.0", "-m", " "])
    assert "already the latest" in refused(["restore", "2.0.0", "-m", "x"])
    cid = fdl(root, ["restore", "1.0.0", "-m", "Rows were lost"]).strip()
    assert cid > bad
    shutil.rmtree(root / "tables")
    shutil.rmtree(root / ".fdl/profiles")
    assert release() == "2.1.0"
    restored, original = manifest(cid), manifest(good)
    assert restored["resources"] == original["resources"]
    assert restored["fdl:restored"] == good
    assert restored["fdl:parent"] == bad
    assert "title" not in restored
    assert rows(site, cid, "main.v") == 1
    entry = vlist()[4]
    assert entry["fdl:restored"] == good
    assert entry["fdl:message"] == "Rows were lost"

    def data_only(version: str) -> str:
        return fdl(root, ["restore", version, "--data-only", "-m", "Only the data"]).strip()

    stale = data_only("1.0.0")
    latest = fdl(root, ["restore", "1.1.0", "-m", "Descriptions are back"]).strip()
    assert release() == "2.2.0"
    fdl(root, ["push", stale])
    assert "make the commit again" in refused(["publish", stale])
    cid2 = data_only("1.0.0")
    assert release() == "2.2.1"
    again = fdl(root, ["publish", cid2])
    assert again.strip().rsplit(" ", 1)[-1] == "2.2.1"
    m = manifest(cid2)
    assert m["fdl:base"] == latest
    assert m["title"] == "Values"
    tbl = resource(m, "main.v")
    assert tbl["description"] == "Values"
    assert tbl["schema"]["fields"][0]["title"] == "Values"
    assert data_manifest(site, cid2, "main.v")[1][0]["data_file"] == data_manifest(site, good, "main.v")[1][0]["data_file"]

    fdl(root, ["expire", "1.0.0", "--yes"])
    assert not (site / f"catalog/{good}").exists()
    assert rows(site, cid2, "main.v") == 1


def test_27_data_and_descriptions_are_committed_apart(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)

    def edit_source(d: Path, fn: Any) -> None:
        p = d / "datapackage.json"
        doc = read_json(p)
        fn(doc)
        write_json(p, doc)

    edit_source(root, lambda doc: doc["fdl:publish"]["h"].__setitem__("url", file_url(site)))

    def refused(d: Path, args: list[str]) -> str:
        out = run(d, args)
        assert out.returncode != 0, f"expected failure for {args!r}"
        return out.stderr

    def add(name: str, content: str) -> None:
        csv = tmp_path / name
        csv.write_text(content, encoding="utf-8")
        fdl(root, ["table", "add", str(csv)])

    def release(d: Path, args: list[str]) -> tuple[str, dict[str, Any]]:
        cid = fdl(d, args).strip()
        fdl(d, ["push"])
        version = fdl(d, ["publish"]).strip().rsplit(" ", 1)[-1]
        return version, read_json(site / f"datapackage-{cid}.json")

    assert "nothing is published" in refused(root, ["commit", "--data-only"])
    add("v.csv", "a,b\n1,2\n")

    def set_first(doc: dict[str, Any]) -> None:
        doc["title"] = "First"
        doc["resources"] = [{"name": "main.v", "description": "First"}]

    edit_source(root, set_first)
    version, first = release(root, ["commit", "--to", "h"])
    assert version == "1.0.0"
    assert "fdl:parent" not in first

    # Checkout without local commits follows the latest version.
    shutil.move(str(root / ".fdl"), str(tmp_path / "state"))
    (root / ".fdl").mkdir()
    shutil.copy2(tmp_path / "state/metadata.db", root / ".fdl/metadata.db")
    whole = ["commit", "--to", "h"]
    assert fdl(root, whole).strip() == "nothing to commit"
    edit_source(root, lambda doc: doc.__setitem__("title", "Retitled"))
    cid = fdl(root, whole).strip()
    nxt = read_json(root / f".fdl/commits/{cid}/datapackage.json")
    assert nxt["fdl:parent"] == first["fdl:commit"]
    assert "fdl:base" not in nxt
    edit_source(root, lambda doc: doc.__setitem__("title", "First"))
    shutil.move(str(root / ".fdl"), str(tmp_path / "fresh"))
    shutil.move(str(tmp_path / "state"), str(root / ".fdl"))

    # Checkout with neither data nor local commits edits descriptions.
    editor = tmp_path / "editor"
    (editor / "docs").mkdir(parents=True)
    (editor / "README.md").write_text("# ds\n", encoding="utf-8")
    shutil.copy2(root / "datapackage.json", editor / "datapackage.json")

    def set_editor(doc: dict[str, Any]) -> None:
        doc["title"] = "Second"
        doc["resources"] = []
        doc["fdl:ducklake"] = {"catalog": "missing.db", "path": "tables/"}

    edit_source(editor, set_editor)

    def describe(column: str, more: str) -> None:
        text = (
            "$schema: https://fdl.queria.io/schemas/v2/table.json\n"
            f"table: main.v\ncolumns:\n  - name: {column}\n    title: Second\n{more}"
        )
        (editor / "docs/v.fdl.yml").write_text(text, encoding="utf-8")

    descriptions = ["commit", "--meta-only"]
    describe("c", "")
    assert "unknown column main.v.c" in refused(editor, descriptions)
    describe("b", "")
    assert "missing.db" in refused(editor, ["commit"])
    version, second = release(editor, descriptions)
    assert version == "1.1.0"
    assert second["fdl:parent"] == first["fdl:commit"]
    assert second["fdl:base"] == first["fdl:commit"]
    assert second["title"] == "Second"
    old, new = resource(first, "main.v"), resource(second, "main.v")
    assert "description" not in new
    assert new["schema"]["fields"][1]["title"] == "Second"
    assert (
        data_manifest(site, first["fdl:commit"], "main.v")[1][0]["data_file"]
        == data_manifest(site, second["fdl:commit"], "main.v")[1][0]["data_file"]
    )
    for key in ["fdl:profile", "fdl:lastColumnId"]:
        assert old[key] == new[key], key
    assert fdl(editor, descriptions).strip() == "nothing to commit"

    data_args = ["commit", "--data-only"]
    assert fdl(root, data_args).strip() == "nothing to commit"
    add("v.csv", "a,b\n1,2\n3,4\n")
    version, third = release(root, data_args)
    assert version == "1.1.1"
    assert third["title"] == "Second"
    v = resource(third, "main.v")
    assert "description" not in v
    assert v["schema"]["fields"][1]["title"] == "Second"
    assert v["fdl:profile"] != new["fdl:profile"]
    assert rows(site, third["fdl:commit"], "main.v") == 2
    add("w.csv", "x\n1\n")
    edit_source(root, lambda doc: doc["resources"].append({"name": "main.w", "title": "New table"}))
    version, fourth = release(root, data_args)
    assert version == "1.2.0"
    assert resource(fourth, "main.w")["title"] == "New table"

    # A commit of one part does not undo a version published since it was made.
    add("w.csv", "x\n1\n2\n")
    stale = fdl(root, data_args).strip()
    fdl(root, ["push"])
    describe("b", "description: Third\n")
    release(editor, descriptions)
    assert "make the commit again from that host" in refused(root, ["publish"])
    _, again = release(root, data_args)
    assert again["fdl:commit"] != stale
    assert resource(again, "main.v")["description"] == "Third"

    # A hidden table loses its profile.
    describe("b", "hidden: true\n")
    _, fifth = release(editor, descriptions)
    v = resource(fifth, "main.v")
    assert v["fdl:hidden"] is True
    assert "fdl:profile" not in v
    assert "title" not in resource(fifth, "main.w")

    # Hidden schema
    describe("b", "primary_key: [b]\n")
    (editor / "docs/main.fdl.yml").write_text(
        "$schema: https://fdl.queria.io/schemas/v2/schema.json\nschema: main\ntitle: All\nhidden: true\n",
        encoding="utf-8",
    )
    release(editor, descriptions)
    add("x.csv", "x\n1\n")
    edit_source(root, lambda doc: doc["resources"][0].__setitem__("primary_key", ["a"]))
    _, sixth = release(root, data_args)
    x = resource(sixth, "main.x")
    assert x["fdl:hidden"] is True
    assert "fdl:profile" not in x
    assert resource(sixth, "main.v")["schema"]["primaryKey"] == ["b"]
    assert fdl(root, data_args).strip() == "nothing to commit"
    assert fdl(editor, descriptions).strip() == "nothing to commit"

    refused(root, ["commit", "--data-only", "--meta-only"])
    edit_source(root, lambda doc: doc.__setitem__("id", "019b76da-a800-7000-8000-000000000001"))
    assert "another dataset id" in refused(root, data_args)


def test_28_file_bounds_let_readers_skip_files(tmp_path: Path) -> None:
    root = ducklake(
        tmp_path,
        0,
        "CREATE TABLE l.main.t AS SELECT range AS a FROM range(1,4);"
        "INSERT INTO l.main.t SELECT range FROM range(10,13);"
        "DELETE FROM l.main.t WHERE a=10",
    )
    with duckdb.connect(str(root / "metadata.db")) as db:
        db.execute("UPDATE ducklake_file_column_stats SET max_value='nan' WHERE min_value='1'")
    site = tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    site = site.resolve()
    source = root / "datapackage.json"
    doc = read_json(source)
    doc["fdl:publish"] = {"h": {"url": file_url(site), "store": str(site)}}
    write_json(source, doc)
    commit = fdl(root, ["commit", "-m", "Update"]).strip()
    fdl(root, ["push"])

    meta_dir = site / f"catalog/{commit}/main.t/metadata"
    schema, entries = data_manifest(site, commit, "main.t")
    fid = field_id_by_name(schema, "a")

    def decode_opt_long(m: dict[int, bytes], k: int) -> int | None:
        return struct.unpack("<q", m[k])[0] if k in m else None

    bounds = []
    for e in entries:
        df = e["data_file"]
        lb = avro_map(df.get("lower_bounds"))
        ub = avro_map(df.get("upper_bounds"))
        bounds.append((decode_opt_long(lb, fid), decode_opt_long(ub, fid)))
        assert avro_map(df.get("null_value_counts")).get(fid) == 0
        assert avro_map(df.get("value_counts")).get(fid) == 3

    assert bounds == [(None, None), (10, 12)]

    # Verify independent Iceberg reader returns exact live rows (1, 2, 3, 11, 12)
    with duckdb.connect() as db:
        db.execute("LOAD iceberg")
        meta = str(meta_dir / "v1.metadata.json")
        all_rows = [r[0] for r in db.execute("SELECT a FROM iceberg_scan(?) ORDER BY a", [meta]).fetchall()]
        assert all_rows == [1, 2, 3, 11, 12]
        assert db.execute("SELECT a FROM iceberg_scan(?) WHERE a IS NULL", [meta]).fetchall() == []
        assert [r[0] for r in db.execute("SELECT a FROM iceberg_scan(?) WHERE a < 5 ORDER BY a", [meta]).fetchall()] == [1, 2, 3]
        assert db.execute("SELECT a FROM iceberg_scan(?) WHERE a > 20", [meta]).fetchall() == []
        assert [r[0] for r in db.execute("SELECT a FROM iceberg_scan(?) WHERE a = 11", [meta]).fetchall()] == [11]


def test_29_ducklake_commit_keeps_only_safe_bounds(tmp_path: Path) -> None:
    root = project(tmp_path, seed=False)
    with duckdb.connect() as db:
        db.execute("LOAD ducklake")
        db.execute(
            f"ATTACH 'ducklake:{root / 'metadata.db'}' AS l (DATA_PATH '{root / 'tables'}/', DATA_INLINING_ROW_LIMIT 0);"
            "CREATE TABLE l.x (i INTEGER, f FLOAT, s VARCHAR, j JSON, b BOOLEAN, n INTEGER[]);"
            "INSERT INTO l.x VALUES (1, 'nan', 'b', '{}', true, [1]), (5, 2.5, 'é', '[]', NULL, [2]);"
            "ALTER TABLE l.x ALTER i SET DATA TYPE BIGINT;"
            "INSERT INTO l.x VALUES (3000000000, -1.5, 'a', '1', false, [3]);"
            "DETACH l;"
        )
    source = root / "datapackage.json"
    doc = read_json(source)
    doc["fdl:ducklake"] = {"catalog": "metadata.db", "path": "tables/"}
    write_json(source, doc)
    commit = fdl(root, ["commit", "-m", "Update"]).strip()
    schema, entries = local_data(root, commit, "main.x")
    assert len(entries) == 2
    first = entries[0]["data_file"]
    second = entries[1]["data_file"]
    fid = lambda name: field_id_by_name(schema, name)

    lb1, ub1 = avro_map(first.get("lower_bounds")), avro_map(first.get("upper_bounds"))
    lb2, ub2 = avro_map(second.get("lower_bounds")), avro_map(second.get("upper_bounds"))
    nc1, nc2 = avro_map(first.get("null_value_counts")), avro_map(second.get("null_value_counts"))

    assert struct.unpack("<q", lb1[fid("i")])[0] == 1
    assert struct.unpack("<q", ub2[fid("i")])[0] == 3_000_000_000
    assert fid("f") not in lb1 and fid("f") not in ub1
    assert struct.unpack("<f", lb2[fid("f")])[0] == -1.5
    assert ub1[fid("s")].decode("utf-8") == "é"
    assert lb1[fid("b")] == b"\x01"
    assert nc1[fid("b")] == 1
    assert nc2[fid("b")] == 0
    assert nc1[fid("f")] == 0
    assert fid("n") not in nc1
    for col_name in ["j", "n"]:
        assert fid(col_name) not in lb1, col_name
        assert fid(col_name) not in ub2, col_name


def test_30_decimals_and_infinities_have_the_same_bounds_locally_and_after_push(tmp_path: Path) -> None:
    rows_sql = (
        "SELECT i::INTEGER AS i, ((i - 150000) * 0.01)::DECIMAL(9, 2) AS small,"
        " CASE WHEN i % 7 > 0 THEN (i - 299999)::DECIMAL(18, 4) END AS negative,"
        " (i::DECIMAL(38, 0) - 150000) * 100000000000000000000 AS wide,"
        " NULL::DECIMAL(18, 2) AS empty,"
        " CASE i WHEN 3 THEN 'inf'::DOUBLE ELSE i END AS up,"
        " CASE i WHEN 3 THEN '-inf'::DOUBLE ELSE i END AS down"
        " FROM range(300000) r(i)"
    )
    expected_map = {
        "i": (0, 299999),
        "small": (-150_000, 149_999),
        "negative": (-2_999_980_000, -10_000),
    }
    wide_val = -15000000000000000000000000

    lake = ducklake(tmp_path, 0, f"CREATE TABLE l.main.t AS {rows_sql}")
    other = tmp_path / "added"
    other.mkdir()
    added = project(other)
    pq_file = other / "t.parquet"
    with duckdb.connect() as db:
        db.execute(f"COPY ({rows_sql}) TO '{pq_file}'")
    fdl(added, ["table", "add", str(pq_file)])

    for root, imported in [(lake, False), (added, True)]:
        site = root.parent / "site"
        commit = fdl(root, ["commit", "-m", "Bounds"]).strip()
        fdl(root, ["push"])
        manifest = read_json(site / f"datapackage-{commit}.json")
        tbl = resource(manifest, "main.t")
        _, local_entries = local_data(root, commit, "main.t")
        _, pub_entries = data_manifest(site, commit, "main.t")
        local_df = local_entries[0]["data_file"]
        pub_df = pub_entries[0]["data_file"]
        l_lb, l_ub = avro_map(local_df.get("lower_bounds")), avro_map(local_df.get("upper_bounds"))
        p_lb, p_ub = avro_map(pub_df.get("lower_bounds")), avro_map(pub_df.get("upper_bounds"))

        for field in tbl["schema"]["fields"]:
            name = field["name"]
            fid = int(field["fdl:id"])
            assert (p_lb.get(fid), p_ub.get(fid)) == (l_lb.get(fid), l_ub.get(fid)), name
            if name == "wide":
                b = p_lb[fid]
                assert int.from_bytes(b, "big", signed=True) == wide_val
                assert len(b) < 16
                continue
            if name not in expected_map:
                assert (p_lb.get(fid), p_ub.get(fid)) == (None, None), f"{name}, imported={imported}"
                continue
            exp_lo, exp_hi = expected_map[name]
            if name == "i":
                assert struct.unpack("<i", p_lb[fid])[0] == exp_lo
                assert struct.unpack("<i", p_ub[fid])[0] == exp_hi
            else:
                assert int.from_bytes(p_lb[fid], "big", signed=True) == exp_lo, name
                assert int.from_bytes(p_ub[fid], "big", signed=True) == exp_hi, name


def test_31_publish_needs_every_file_and_push_brings_them_back(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    cid = fdl(root, ["commit"]).strip()
    fdl(root, ["push"])
    manifest = read_json(site / f"datapackage-{cid}.json")
    tbl = manifest["resources"][0]
    paths = [
        first_key(site, cid, "main.t"),
        tbl["fdl:profile"]["path"],
        f"catalog/{cid}/main.t/metadata/data.avro",
        f"catalog/{cid}/main.t/metadata/snap-1.avro",
        f"catalog/{cid}/main.t/metadata/v1.metadata.json",
    ]
    for rel in paths:
        (site / rel).unlink()
        out = run(root, ["publish"])
        assert out.returncode != 0 and rel in out.stderr, out.stderr
        assert not (site / "datapackage.json").exists()
        fdl(root, ["push"])

    data = site / first_key(site, cid, "main.t")
    raw = data.read_bytes()
    data.write_bytes(raw[1:])
    assert run(root, ["publish"]).returncode != 0
    data.write_bytes(raw)
    fdl(root, ["publish"])
    assert len(read_json(site / "datapackage.json")["resources"]) == 1


def test_32_ducklake_files_keep_the_hash_of_the_previous_commit(tmp_path: Path) -> None:
    root = ducklake(tmp_path, 0, "CREATE TABLE l.main.a AS SELECT 1 AS x")
    site = tmp_path / "site"

    def do_commit(more: list[str]) -> tuple[str, str | None, bool]:
        out = run(root, ["commit", *more])
        assert out.returncode == 0, out.stderr
        cid = out.stdout.strip()
        _, entries = local_data(root, cid, "main.a")
        assert len(entries) == 1
        uri = entries[0]["data_file"]["file_path"]
        f_resolved = file_url(root.resolve())
        f_raw = file_url(root)
        if uri.startswith(f_resolved):
            rel = uri[len(f_resolved) :]
        elif uri.startswith(f_raw):
            rel = uri[len(f_raw) :]
        else:
            raise AssertionError(f"unexpected uri {uri!r}")
        key = f"fdl.sha256.{sha256_hex(rel.encode('utf-8'))}"
        meta = read_json(root / f".fdl/commits/{cid}/catalog/main.a/metadata/v1.metadata.json")
        h = meta["properties"].get(key)
        warned = "committed without a hash" in out.stderr
        return rel, h, warned

    def describe(title: str) -> None:
        source = root / "datapackage.json"
        doc = read_json(source)
        doc["title"] = title
        write_json(source, doc)

    rel_path, recorded, warned = do_commit([])
    raw = (root / rel_path).read_bytes()
    expected_hash = f"sha256:{sha256_hex(raw)}"
    assert recorded == expected_hash
    assert not warned
    fdl(root, ["push"])
    fdl(root, ["publish"])

    # Data is only on the host from here on.
    (root / rel_path).unlink()
    describe("A")
    assert do_commit([])[1] == expected_hash
    other = bytearray(raw)
    other[0] ^= 1
    (site / rel_path).write_bytes(bytes(other))
    fdl(root, ["push"])
    (site / rel_path).write_bytes(bytes(other[1:]))
    describe("B")
    do_commit([])
    assert run(root, ["push"]).returncode != 0

    shutil.rmtree(root / ".fdl/commits")
    (root / ".fdl/HEAD").unlink()
    _, recorded, warned = do_commit([])
    assert recorded is None and warned

    # Before the first publication there is no version that knows the hash.
    (site / "datapackage.json").unlink()
    shutil.rmtree(site / "releases")
    shutil.rmtree(root / ".fdl/commits")
    (root / ".fdl/HEAD").unlink()
    (site / rel_path).write_bytes(raw[1:])
    assert run(root, ["commit", "--to", "h"]).returncode != 0
    (site / rel_path).write_bytes(raw)
    _, recorded, warned = do_commit(["--to", "h"])
    assert recorded == expected_hash
    assert not warned
    read_file = root / ".fdl/read.json"
    assert read_file.is_file()
    (site / rel_path).write_bytes(bytes(other))
    fdl(root, ["push"])
    assert not read_file.exists()


def test_33_the_next_build_writes_on_the_fetched_ducklake_catalog(tmp_path: Path) -> None:
    sql = (
        "CREATE TABLE l.main.gone AS SELECT 'dropped-value' AS v;"
        "DROP TABLE l.main.gone;"
        "CREATE TABLE l.main.a AS SELECT 1 AS x, 'replaced-value' AS v;"
        "CREATE OR REPLACE TABLE l.main.a AS SELECT unnest([1, 2, 3]) AS x, 'kept' AS v;"
        "DELETE FROM l.main.a WHERE x = 2;"
        "CREATE VIEW l.main.w AS SELECT x FROM l.main.a"
    )
    root = ducklake(tmp_path, 0, sql)
    site = tmp_path / "site"
    doc = read_json(root / "datapackage.json")
    doc["resources"] = []
    write_json(root / "datapackage.json", doc)

    def checkout(name: str) -> Path:
        to = tmp_path / name
        to.mkdir()
        for fname in ["datapackage.json", "README.md"]:
            shutil.copy2(root / fname, to / fname)
        return to

    first = checkout("first")
    assert "nothing is published" in fdl(first, ["ducklake", "fetch"])
    assert not (first / "metadata.db").exists()

    cid = fdl(root, ["commit"]).strip()
    assert "nothing to commit" in fdl(root, ["commit"])
    fdl(root, ["push"])
    kept = site / f"commits/{cid}.db"
    raw = kept.read_bytes()
    kept.unlink()
    assert run(root, ["publish"]).returncode != 0
    fdl(root, ["push"])
    fdl(root, ["publish"])
    assert b"kept" in raw and b"dropped-value" not in raw and b"replaced-value" not in raw
    assert str(root).encode("utf-8") not in raw

    nxt = checkout("next")
    source = read_json(nxt / "datapackage.json")
    source["fdl:id"] = source.pop("id")
    write_json(nxt / "datapackage.json", source)
    assert "1.0.0" in fdl(nxt, ["ducklake", "fetch"])

    def data_path(file: Path) -> str:
        with duckdb.connect(str(file)) as db:
            return db.execute("SELECT value FROM ducklake_metadata WHERE key = 'data_path'").fetchone()[0]

    assert data_path(kept) == "https://example.com/ds/tables/"
    with duckdb.connect() as db:
        db.execute(f"ATTACH '{kept}' AS c (READ_ONLY)")
        storage = db.execute(
            "SELECT tags['storage_version'] FROM duckdb_databases() WHERE database_name = 'c'"
        ).fetchone()[0]
    assert storage == "v1.5.0+"
    entry = read_json(site / f"datapackage-{cid}.json")["fdl:ducklakeCatalog"]
    assert entry["dataPath"] == "https://example.com/ds/tables/"
    assert data_path(nxt / "metadata.db") == "tables/"
    assert run(nxt, ["ducklake", "fetch"]).returncode != 0

    with duckdb.connect() as db:
        db.execute("LOAD ducklake")
        db.execute(
            f"ATTACH 'ducklake:{nxt / 'metadata.db'}' AS l "
            f"(DATA_PATH '{site / 'tables'}/', OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0);"
            "INSERT INTO l.main.a VALUES (4, 'added');"
        )
        total = db.execute("SELECT sum(x) FROM l.main.w").fetchone()[0]
        assert total == 8
        db.execute("DETACH l")

    added = fdl(nxt, ["commit", "--to", "h"]).strip()
    fdl(nxt, ["push"])
    assert "1.0.1" in fdl(nxt, ["publish"])
    _, added_entries = data_manifest(site, added, "main.a")
    _, first_entries = data_manifest(site, cid, "main.a")
    assert len(added_entries) == 2
    assert any(e["data_file"] == first_entries[0]["data_file"] for e in added_entries)

    src_path = nxt / "datapackage.json"
    d = read_json(src_path)
    d["title"] = "Other"
    write_json(src_path, d)
    described = fdl(nxt, ["commit", "--meta-only"]).strip()
    restored = fdl(nxt, ["restore", "1.0.0", "-m", "Back"]).strip()

    def cat_path(c: str) -> str:
        return read_json(nxt / f".fdl/commits/{c}/datapackage.json")["fdl:ducklakeCatalog"]["path"]

    assert cat_path(described) == f"commits/{added}.db"
    assert cat_path(restored) == f"commits/{cid}.db"
    fdl(nxt, ["push"])
    fdl(nxt, ["publish"])

    fdl(nxt, ["expire", "1.0.1", "--yes"])
    assert not (site / f"commits/{added}.db").exists()
    assert kept.exists()


def test_34_the_next_build_goes_on_from_the_last_pushed_commit(tmp_path: Path) -> None:
    sql = (
        "CREATE SCHEMA l._source;"
        "CREATE TABLE l._source.raw AS SELECT 1 AS x;"
        "CREATE TABLE l.main.a AS SELECT 1 AS x"
    )
    root = ducklake(tmp_path, 0, sql)
    site = tmp_path / "site"
    doc = read_json(root / "datapackage.json")
    doc["resources"] = []
    write_json(root / "datapackage.json", doc)

    def checkout(name: str) -> Path:
        to = tmp_path / name
        to.mkdir()
        for fname in ["datapackage.json", "README.md"]:
            shutil.copy2(root / fname, to / fname)
        return to

    def build(d: Path, bsql: str) -> None:
        with duckdb.connect() as db:
            db.execute("LOAD ducklake")
            db.execute(
                f"ATTACH 'ducklake:{d / 'metadata.db'}' AS l "
                f"(DATA_PATH '{site / 'tables'}/', OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0);"
                f"{bsql}; DETACH l"
            )

    def save(d: Path) -> str:
        out = run(d, ["commit", "--to", "h"])
        assert out.returncode == 0, out.stderr
        assert "warning: no profile" not in out.stderr, out.stderr
        cid = out.stdout.strip()
        fdl(d, ["push"])
        return cid

    def manifest(cid: str) -> dict[str, Any]:
        return read_json(site / f"datapackage-{cid}.json")

    none = checkout("none")
    assert "nothing is published" in fdl(none, ["ducklake", "fetch", "--pushed"])

    first = fdl(root, ["commit"]).strip()
    fdl(root, ["push"])
    nxt = checkout("next")
    assert first in fdl(nxt, ["ducklake", "fetch", "--pushed"])
    assert "nothing to commit" in fdl(nxt, ["commit"])
    assert f"{first} as 1.0.0" in fdl(nxt, ["publish"])

    second = checkout("second")
    assert "1.0.0" in fdl(second, ["ducklake", "fetch", "--pushed"])
    assert not (second / ".fdl/HEAD").exists()
    build(second, "CREATE OR REPLACE TABLE l._source.raw AS SELECT 2 AS x")
    sources = save(second)
    build(second, "CREATE TABLE l.main.b AS SELECT 2 AS x")
    saved = save(second)
    assert manifest(saved)["fdl:parent"] == sources
    fdl(second, ["push", sources])

    third = checkout("third")
    assert saved in fdl(third, ["ducklake", "fetch", "--pushed"])
    build(third, "CREATE TABLE l.main.c AS SELECT 2 AS x")
    done = save(third)
    result = manifest(done)
    assert result["fdl:parent"] == saved
    for name in ["_source.raw", "main.a", "main.b"]:
        now, before = resource(result, name), manifest(saved)
        assert data_manifest(site, done, name)[1][0]["data_file"] == data_manifest(site, saved, name)[1][0]["data_file"]
        assert now["fdl:profile"] == resource(before, name)["fdl:profile"]
    assert "fdl:profile" in resource(result, "main.b")

    other = checkout("other")
    assert "1.0.0" in fdl(other, ["ducklake", "fetch"])
    build(other, "CREATE TABLE l.main.d AS SELECT 2 AS x")
    published = save(other)
    fdl(other, ["publish"])
    build(third, "CREATE TABLE l.main.e AS SELECT 2 AS x")
    abandoned = save(third)
    assert manifest(abandoned)["fdl:parent"] == published
    out = run(checkout("last"), ["ducklake", "fetch", "--pushed"])
    assert "catalog of 1.1.0" in out.stdout, out.stdout
    assert abandoned in out.stderr, out.stderr

    build(other, "CREATE TABLE l.main.f AS SELECT 2 AS x")
    save(other)
    build(other, "CREATE TABLE l.main.g AS SELECT 2 AS x")
    fdl(other, ["commit", "--to", "h"])
    build(other, "CREATE TABLE l.main.h AS SELECT 2 AS x")
    saved2 = save(other)
    describe = checkout("describe")
    src = describe / "datapackage.json"
    d = read_json(src)
    d["title"] = "Other"
    write_json(src, d)
    fdl(describe, ["commit", "--meta-only"])
    fdl(describe, ["push"])
    fdl(describe, ["publish"])
    going = checkout("going")
    assert saved2 in fdl(going, ["ducklake", "fetch", "--pushed"])

    fdl(other, ["publish", saved2])
    fdl(other, ["restore", "1.1.0", "-m", "Wrong"])
    fdl(other, ["push"])
    restored_ver = fdl(other, ["publish"]).strip().rsplit(" ", 1)[-1]

    def refused(name: str) -> None:
        o = run(checkout(name), ["ducklake", "fetch", "--pushed"])
        assert f"catalog of {restored_ver}" in o.stdout, o.stdout
        assert "which is not the latest" in o.stderr, o.stderr

    refused("back")
    build(going, "CREATE TABLE l.main.i AS SELECT 2 AS x")
    save(going)
    refused("again")


def test_35_a_catalog_that_was_not_kept_or_has_no_url_is_a_change(tmp_path: Path) -> None:
    root = ducklake(tmp_path, 0, "CREATE TABLE l.main.a AS SELECT 1 AS x")
    source = root / "datapackage.json"

    def set_host(url: str) -> None:
        doc = read_json(source)
        doc["fdl:publish"]["h"]["url"] = url
        write_json(source, doc)

    def same() -> None:
        assert fdl(root, ["commit"]).strip() == "nothing to commit"

    site = tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    set_host(file_url(site))
    cid = fdl(root, ["commit"]).strip()
    same()
    mpath = root / f".fdl/commits/{cid}/datapackage.json"
    manifest = read_json(mpath)
    manifest.pop("fdl:ducklakeCatalog")
    write_json(mpath, manifest)
    fdl(root, ["push"])
    fdl(root, ["publish"])

    def kept() -> dict[str, Any]:
        c = fdl(root, ["commit"]).strip()
        return read_json(root / f".fdl/commits/{c}/datapackage.json")["fdl:ducklakeCatalog"]

    assert isinstance(kept()["path"], str)
    same()
    fdl(root, ["push"])
    assert "1.0.1" in fdl(root, ["publish"])
    set_host("https://example.com/ds/")
    assert kept()["dataPath"] == "https://example.com/ds/tables/"
    same()


def test_36_the_kept_ducklake_catalog_holds_nothing_that_is_gone(tmp_path: Path) -> None:
    def run_kept(idx: int, sql: str) -> tuple[bytes | None, str]:
        sub = tmp_path / f"k_{idx}"
        sub.mkdir()
        sql_resolved = sql.replace("ROOT", str(sub.resolve()))
        root = ducklake(sub, 0, sql_resolved)
        site = sub / "site"
        site.mkdir(parents=True, exist_ok=True)
        source = root / "datapackage.json"
        doc = read_json(source)
        doc["fdl:publish"]["h"]["url"] = file_url(site)
        write_json(source, doc)
        out = run(root, ["commit"])
        assert out.returncode == 0, out.stderr
        cid = out.stdout.strip()
        manifest = read_json(root / f".fdl/commits/{cid}/datapackage.json")
        db_path = root / f".fdl/commits/{cid}.db"
        raw = db_path.read_bytes() if db_path.exists() else None
        assert ("fdl:ducklakeCatalog" in manifest) == (raw is not None)
        if "fdl:ducklakeCatalog" in manifest:
            assert "dataPath" not in manifest["fdl:ducklakeCatalog"]
        place = sub.name.encode("utf-8")
        if raw is not None:
            assert b"zz-gone" not in raw and place not in raw, sql
        return raw, out.stderr

    ok_sqls = [
        "CREATE TABLE l.main.a AS SELECT 'zz-gone' AS v; DELETE FROM l.main.a; INSERT INTO l.main.a VALUES ('kept')",
        "CREATE TABLE l.main.a AS SELECT 'zz-gone' AS v, 1 AS x; DELETE FROM l.main.a;"
        " INSERT INTO l.main.a VALUES ('kept', 1); ALTER TABLE l.main.a DROP COLUMN x",
        "CREATE TABLE l.main.a AS SELECT 1 AS x; CREATE MACRO l.main.m() AS 'zz-gone'; DROP MACRO l.main.m",
        "CREATE TABLE l.main.a AS SELECT 1 AS x; CREATE SCHEMA l._tabledoc;"
        " CREATE TABLE l._tabledoc.d AS SELECT 'zz-gone' AS v",
        "CREATE TABLE l.main.a AS SELECT 1 AS x;"
        " COPY (SELECT 2 AS x) TO 'ROOT/ds/tables/main/a/added.parquet';"
        " CALL ducklake_add_data_files('l', 'a', 'ROOT/ds/tables/main/a/added.parquet')",
    ]
    for i, sql in enumerate(ok_sqls):
        raw, warning = run_kept(i, sql)
        assert raw is not None, f"{sql}: {warning}"

    bad_views = [
        "SELECT * FROM read_parquet('ROOT/ds/tables/main/a/*.parquet')",
        "SELECT * FROM glob('/elsewhere/raw/*.csv')",
        "FROM 'ROOT/ds/tables/main/a/*.parquet'",
    ]
    for j, view in enumerate(bad_views, start=10):
        raw, warning = run_kept(j, f"CREATE TABLE l.main.a AS SELECT 1 AS x; CREATE VIEW l.main.w AS {view}")
        assert raw is None and "the SQL of w names a directory" in warning, warning

    slash_sql = (
        "CREATE TABLE l.main.a AS SELECT 'a/b' AS x;"
        " CREATE VIEW l.main.w AS SELECT split_part(x, '/', 1) AS y FROM l.main.a"
    )
    assert run_kept(20, slash_sql)[0] is not None


def test_37_the_kept_ducklake_catalog_has_no_statistics_that_may_be_wrong(tmp_path: Path) -> None:
    sql = (
        "CREATE TABLE l.main.a AS SELECT range::DECIMAL(18, 2) AS narrow,"
        " range::DECIMAL(19, 2) AS wide, {'x': range::DECIMAL(38, 4)} AS nested,"
        " range::DECIMAL(19, 2) AS changed"
        " FROM range(10);"
        "ALTER TABLE l.main.a ALTER changed SET DATA TYPE DOUBLE"
    )
    root = ducklake(tmp_path, 0, sql)
    with duckdb.connect(str(root / "metadata.db")) as db:
        db.execute(
            "UPDATE ducklake_file_column_stats s SET min_value = '4', max_value = '5'"
            " FROM ducklake_column k WHERE k.column_id = s.column_id AND k.table_id = s.table_id"
            " AND k.column_type IN ('decimal(19,2)', 'decimal(38,4)')"
        )
    cid = fdl(root, ["commit"]).strip()

    def found(catalog: str) -> list[int]:
        with duckdb.connect() as db:
            db.execute("LOAD ducklake")
            db.execute(
                f"ATTACH 'ducklake:{root / catalog}' AS l "
                f"(READ_ONLY, DATA_PATH '{root / 'tables'}/', OVERRIDE_DATA_PATH true)"
            )
            res = [
                db.execute(f"SELECT count(*) FROM l.main.a WHERE {flt}").fetchone()[0]
                for flt in ["narrow = 9", "wide = 9", "nested.x = 9", "changed = 9"]
            ]
            db.execute("DETACH l")
            return res

    _, wide, _, changed = found("metadata.db")
    assert [wide, changed] == [0, 0]
    copy_rel = f".fdl/commits/{cid}.db"
    attached = "attached.db"
    shutil.copy2(root / copy_rel, root / attached)
    assert found(attached) == [1, 1, 1, 1]

    _, entries = local_data(root, cid, "main.a")
    df = entries[0]["data_file"]
    lb, ub = avro_map(df.get("lower_bounds")), avro_map(df.get("upper_bounds"))
    for col_id in [1, 2]:
        assert int.from_bytes(lb[col_id], "big", signed=True) == 0
        assert int.from_bytes(ub[col_id], "big", signed=True) == 900

    with duckdb.connect(str(root / copy_rel)) as db:
        kept = db.execute(
            "SELECT string_agg(column_type || ':' || max_value, ',')"
            " FROM ducklake_file_column_stats JOIN ducklake_column USING (table_id, column_id)"
        ).fetchone()[0]
    assert kept == "decimal(18,2):9.00"


def test_38_wide_decimals_have_the_bounds_of_their_own_column(tmp_path: Path) -> None:
    sql = (
        "CREATE TABLE l.main.a AS SELECT range::DECIMAL(38, 2) AS x,"
        " (-range)::DECIMAL(38, 2) AS y FROM range(10);"
        "ALTER TABLE l.main.a RENAME x TO z;"
        "ALTER TABLE l.main.a RENAME y TO x;"
        "ALTER TABLE l.main.a RENAME z TO y"
    )
    root = ducklake(tmp_path, 0, sql)

    def do_commit() -> tuple[dict[str, Any], list[dict[str, Any]]]:
        cid = fdl(root, ["commit"]).strip()
        manifest = read_json(root / f".fdl/commits/{cid}/datapackage.json")
        _, entries = local_data(root, cid, "main.a")
        return resource(manifest, "main.a"), entries

    tbl, entries = do_commit()
    names = [f["name"] for f in tbl["schema"]["fields"]]
    assert names == ["y", "x"]
    df = entries[0]["data_file"]
    lb, ub = avro_map(df.get("lower_bounds")), avro_map(df.get("upper_bounds"))
    assert int.from_bytes(lb[1], "big", signed=True) == 0
    assert int.from_bytes(lb[2], "big", signed=True) == -900
    assert int.from_bytes(ub[1], "big", signed=True) == 900
    assert int.from_bytes(ub[2], "big", signed=True) == 0

    # Another file at the same path says nothing about the one of the catalog.
    fpath = uri_to_path(df["file_path"])
    fpath.write_bytes(fpath.read_bytes() + b"\n")
    shutil.rmtree(root / ".fdl")
    _, entries2 = do_commit()
    df2 = entries2[0]["data_file"]
    assert not avro_map(df2.get("lower_bounds")) and not avro_map(df2.get("upper_bounds"))


def test_39_wide_decimals_keep_bounds_and_key_checks_without_the_file(tmp_path: Path) -> None:
    sql = "CREATE TABLE l.main.a AS SELECT range AS id, range::DECIMAL(38, 2) AS x FROM range(10)"
    root = ducklake(tmp_path, 0, sql)

    def do_commit(title: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        (root / "a.fdl.yml").write_text(f"table: main.a\ntitle: {title}\nprimary_key: [id]\n", encoding="utf-8")
        cid = fdl(root, ["commit"]).strip()
        manifest = read_json(root / f".fdl/commits/{cid}/datapackage.json")
        _, entries = local_data(root, cid, "main.a")
        return resource(manifest, "main.a"), entries

    first, entries = do_commit("One")
    df = entries[0]["data_file"]
    lb, ub = avro_map(df.get("lower_bounds")), avro_map(df.get("upper_bounds"))
    assert struct.unpack("<q", lb[1])[0] == 0
    assert struct.unpack("<q", ub[1])[0] == 9
    assert int.from_bytes(lb[2], "big", signed=True) == 0
    assert int.from_bytes(ub[2], "big", signed=True) == 900
    assert "fdl:unchecked" not in first

    uri_to_path(df["file_path"]).unlink()
    second, entries2 = do_commit("Two")
    assert entries2[0]["data_file"] == df
    assert "fdl:unchecked" not in second


def test_40_deleted_rows_are_restored_without_local_files(tmp_path: Path) -> None:
    sql = "CREATE TABLE l.main.a AS SELECT unnest([1, 2, 3]) AS x; DELETE FROM l.main.a WHERE x = 2"
    root = ducklake(tmp_path, 0, sql)
    site = tmp_path / "site"
    cid = fdl(root, ["commit"]).strip()
    fdl(root, ["push"])
    fdl(root, ["publish"])
    doc = read_json(site / f"catalog/{cid}/main.a/metadata/v1.metadata.json")
    key = first_key(site, cid, "main.a")
    prop = f"fdl.delete-source.{sha256_hex(key.encode('utf-8'))}"
    deletes = json.loads(doc["properties"][prop])
    assert deletes["hash"].startswith("sha256:")
    del_path = site / deletes["path"]
    del_path.unlink()
    assert run(root, ["publish", cid]).returncode != 0
    fdl(root, ["push"])
    assert del_path.exists()

    source = root / "datapackage.json"
    sdoc = read_json(source)
    sdoc["title"] = "Other"
    write_json(source, sdoc)
    fdl(root, ["commit"])
    fdl(root, ["push"])
    fdl(root, ["publish"])
    clone = tmp_path / "clone"
    clone.mkdir()
    write_json(clone / "datapackage.json", sdoc)
    back = fdl(clone, ["restore", "1.0.0", "-m", "Back"]).strip()
    fdl(clone, ["push"])
    fdl(clone, ["publish"])
    puffin = (site / f"catalog/{back}/main.a/data/deletes.puffin").read_bytes()
    assert b'"created-by":"fdl"' in puffin or b'"created-by": "fdl"' in puffin


def test_41_an_expired_version_loses_its_data_and_manifest(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    csv = tmp_path / "daily.csv"

    def release(value: str) -> str:
        csv.write_text(f"day\n{value}\n", encoding="utf-8")
        fdl(root, ["table", "add", str(csv)])
        cid = fdl(root, ["commit", "-m", value]).strip()
        fdl(root, ["push"])
        fdl(root, ["publish"])
        return cid

    ids = [release(v) for v in ["one", "two", "three"]]
    daily0 = site / first_key(site, ids[0], "main.daily")
    daily1 = site / first_key(site, ids[1], "main.daily")
    daily2 = site / first_key(site, ids[2], "main.daily")
    shared_t = site / first_key(site, ids[0], "main.t")

    def refused(args: list[str]) -> str:
        out = run(root, args)
        assert out.returncode != 0, f"expected failure for {args!r}"
        return out.stderr

    fdl(root, ["restore", "1.0.1", "-m", "Back"])
    fdl(root, ["push"])
    vlist_path = site / "datapackage.json"

    assert "is the latest" in refused(["expire", "1.0.2", "--yes"])
    assert "no version" in refused(["expire", "9.0.0", "--yes"])
    before = read_json(vlist_path)
    shown = fdl(root, ["expire", "1.0.0", "1.0.1"])
    assert "nothing is deleted yet" in shown, shown
    assert read_json(vlist_path) == before

    (site / "versions").mkdir()
    (site / "versions/x").write_text("", encoding="utf-8")
    assert "Python CLI" in refused(["expire", "1.0.0"])
    shutil.rmtree(site / "versions")

    fdl(root, ["expire", "1.0.0", "1.0.1", "--yes"])
    assert not daily0.exists()
    assert not (site / f"datapackage-{ids[0]}.json").exists()
    assert not (site / f"catalog/{ids[0]}").exists()
    assert daily1.exists()
    assert shared_t.exists()
    entry = read_json(vlist_path)["resources"][0]
    assert isinstance(entry.get("fdl:expired"), str)
    assert "fdl:expiring" not in entry and "fdl:catalog" not in entry and "hash" not in entry
    assert "nothing left to delete" in fdl(root, ["expire", "1.0.0", "--yes"])

    assert "was expired" in refused(["diff", "1.0.0", "1.0.2"])
    assert "was expired" in refused(["restore", "1.0.0", "-m", "x"])
    assert "was deleted" in refused(["push", ids[0]])
    assert "was deleted" in refused(["publish", ids[0]])

    stopped = read_json(vlist_path)
    stopped["resources"][0]["fdl:expiring"] = True
    write_json(vlist_path, stopped)
    assert "is being deleted" in refused(["push"])
    assert "is being deleted" in refused(["publish"])
    assert "--resume" in refused(["expire", "1.0.1", "--yes"])
    fdl(root, ["expire", "1.0.1", "--yes", "--resume"])
    assert "fdl:expiring" not in read_json(vlist_path)["resources"][0]
    assert "1.0.3" in fdl(root, ["publish"])
    assert daily2.exists()


def test_42_legacy_withdrawn_and_commits_dir_manifests_stay_readable(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    csv = tmp_path / "people.csv"

    def release(value: str) -> str:
        csv.write_text(f"name\n{value}\n", encoding="utf-8")
        fdl(root, ["table", "add", str(csv)])
        cid = fdl(root, ["commit", "-m", value]).strip()
        fdl(root, ["push"])
        fdl(root, ["publish"])
        return cid

    _first = release("one")
    second = release("two")

    (site / "commits").mkdir(parents=True, exist_ok=True)
    shutil.move(str(site / f"datapackage-{second}.json"), str(site / f"commits/{second}.json"))
    vlist_path = site / "datapackage.json"
    vlist = read_json(vlist_path)
    entries = vlist["resources"]
    for k in ["hash", "created", "fdl:published", "fdl:catalog"]:
        entries[0].pop(k, None)
    entries[0]["fdl:withdrawn"] = "Personal data"
    entries[1]["path"] = f"commits/{second}.json"
    vlist_path.write_text(json.dumps(vlist, indent=2), encoding="utf-8")
    write_json(site / "releases/1.0.0.withdrawn.json", {"reason": "Personal data"})
    rec = read_json(site / "releases/1.0.1.json")
    rec["path"] = f"commits/{second}.json"
    (site / "releases/1.0.1.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")

    log = fdl(root, ["log"])
    assert "(withdrawn: Personal data)" in log, log
    out = run(root, ["url", "1.0.0"])
    assert out.returncode != 0
    assert "was withdrawn: Personal data" in out.stderr, out.stderr
    assert second in fdl(root, ["url", "1.0.1"])

    down = tmp_path / "down"
    fdl(down, ["init", "--name", "down"])
    fdl(down, ["add", "up", file_url(site), "--version", "^1.0.0"])
    fdl(down, ["lock"])
    lock = read_json(down / "fdl-lock.json")
    assert lock["dependencies"]["up"]["version"] == "1.0.1"
    assert lock["dependencies"]["up"]["commit"] == second

    _third = release("three")
    updated = read_json(vlist_path)
    assert updated["resources"][2]["fdl:version"] == "1.0.2"


def test_43_documents_are_distributed_and_versioned(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    source = root / "datapackage.json"
    doc = read_json(source)
    doc["fdl:publish"]["h"]["url"] = file_url(site)
    doc["image"] = "cover.png"
    write_json(source, doc)

    def write(name: str, text: str) -> None:
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    table_name = "main.t"
    write("cover.png", "cover")
    write("README.md", "![plan](img/plan.svg)\n")
    write("img/plan.svg", "<svg/>")
    write("docs/t.fdl.md", f"---\ntable: {table_name}\ndocuments: [a.pdf, a/b.txt]\n---\n# How to read it\n")
    write("a.pdf", "%PDF")
    write("a/b.txt", "b")

    def release(args: list[str]) -> tuple[str, dict[str, Any]]:
        cid = fdl(root, args).strip()
        fdl(root, ["push"])
        version = fdl(root, ["publish"]).strip().rsplit(" ", 1)[-1]
        return version, read_json(site / f"datapackage-{cid}.json")

    def text_of(manifest: dict[str, Any], name: str) -> str:
        return (site / resource(manifest, name)["path"]).read_text(encoding="utf-8")

    _, first = release(["commit"])
    subject = [table_name]
    for name, about, role, mediatype in [
        ("README.md", [""], "guide", "text/markdown"),
        ("cover.png", [""], "image", "image/png"),
        ("img/plan.svg", None, None, "image/svg+xml"),
        ("docs/t.fdl.md", subject, "guide", "text/markdown"),
        ("a.pdf", subject, None, "application/pdf"),
    ]:
        d = resource(first, name)
        assert d.get("fdl:about") == about, name
        assert d.get("fdl:role") == role, name
        assert d["mediatype"] == mediatype, name

    assert text_of(first, "docs/t.fdl.md") == "# How to read it\n"
    assert "image" not in first

    assert fdl(root, ["commit"]).strip() == "nothing to commit"
    write("README.md", "New\n")
    version, second = release(["commit", "--meta-only"])
    assert version == "1.1.0"
    assert text_of(second, "README.md") == "New\n"
    assert resource(first, "a.pdf")["path"] == resource(second, "a.pdf")["path"]
    changes = fdl(root, ["diff", "1.0.0", "1.1.0"])
    assert "document README.md: changed" in changes, changes
    assert "document img/plan.svg: removed" in changes, changes
    assert "a.pdf" not in changes, changes

    assert fdl(root, ["commit", "--data-only"]).strip() == "nothing to commit"
    write("README.md", "Draft\n")
    csv = tmp_path / "more.csv"
    csv.write_text("a\n1\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    _, third = release(["commit", "--data-only"])
    assert text_of(third, "README.md") == "New\n"

    assert text_of(release(["restore", "1.0.0", "-m", "back", "--data-only"])[1], "README.md") == "New\n"
    assert "plan" in text_of(release(["restore", "1.0.0", "-m", "back"])[1], "README.md")

    asset = site / resource(first, "a.pdf")["path"]
    asset.unlink()
    head = (root / ".fdl/HEAD").read_text(encoding="utf-8").strip()
    assert run(root, ["publish", head]).returncode != 0
    fdl(root, ["push"])
    assert asset.exists()

    only = site / resource(second, "README.md")["path"]
    fdl(root, ["expire", "1.1.0", "1.2.0", "2.0.0", "--yes"])
    assert not only.exists()
    assert asset.exists()


def test_44_files_that_tables_name_are_distributed_with_the_data(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    source = root / "datapackage.json"
    doc = read_json(source)
    doc["fdl:publish"]["h"]["url"] = file_url(site)
    write_json(source, doc)
    asset_dir = root / "data/assets"
    asset_dir.mkdir(parents=True)

    def photo(text: str) -> str:
        h = sha256_hex(text.encode("utf-8"))
        (asset_dir / f"{h}.png").write_text(text, encoding="utf-8")
        return h

    csv = tmp_path / "photos.csv"

    def make_table(hashes: list[str]) -> None:
        rows_txt = "".join(f"1,{h}\n" for h in hashes)
        csv.write_text(f"id,sha256\n{rows_txt}2,\n", encoding="utf-8")
        fdl(root, ["table", "add", str(csv)])

    def release(args: list[str]) -> dict[str, Any]:
        cid = fdl(root, args).strip()
        fdl(root, ["push"])
        fdl(root, ["publish"])
        return read_json(site / f"datapackage-{cid}.json")

    def listed(manifest: dict[str, Any]) -> list[str]:
        return sorted(
            r["path"][len("assets/") :]
            for r in manifest["resources"]
            if r.get("fdl:role") == "asset"
        )

    def refused() -> str:
        out = run(root, ["commit"])
        assert out.returncode != 0
        return out.stderr

    a, b = photo("a"), photo("b")
    make_table([a, b, a])
    (root / "photos.fdl.yml").write_text("table: main.photos\ncolumns: [{name: sha256, asset: true}]", encoding="utf-8")
    first = release(["commit"])
    assert listed(first) == sorted([a, b])
    asset = resource(first, f"assets/{a}")
    assert asset["fdl:about"] == ["main.photos"]
    assert asset["mediatype"] == "image/png"
    assert asset["bytes"] == 1
    assert (site / f"assets/{a}").read_bytes() == b"a"
    assert fdl(root, ["commit"]).strip() == "nothing to commit"

    # Older FDL left assets out
    head = (root / ".fdl/HEAD").read_text(encoding="utf-8")
    mpath = root / f".fdl/commits/{head.strip()}/datapackage.json"
    whole = mpath.read_bytes()
    old = read_json(mpath)
    old["resources"] = [r for r in old["resources"] if r.get("fdl:role") != "asset"]
    write_json(mpath, old)
    cid = fdl(root, ["commit"]).strip()
    found = read_json(root / f".fdl/commits/{cid}/datapackage.json")
    assert listed(found) == sorted([a, b])
    mpath.write_bytes(whole)
    (root / ".fdl/HEAD").write_text(head, encoding="utf-8")

    (asset_dir / f"{a}.png").unlink()
    c = photo("c")
    photo("unused")
    make_table([a, c])
    second = release(["commit", "--data-only"])
    assert listed(second) == sorted([a, c])
    changes = fdl(root, ["diff", "1.0.0", "1.0.1"])
    assert "assets/" not in changes, changes

    (root / "README.md").write_text("Photos\n", encoding="utf-8")
    saved = tmp_path / "before-change.db"
    shutil.copy2(root / ".fdl/metadata.db", saved)
    make_table([b])
    third = release(["commit", "--meta-only"])
    assert listed(third) == sorted([a, c])
    restore = ["restore", "1.0.0", "--data-only", "-m", "back"]
    assert "uncommitted DuckLake changes" in run(root, restore).stderr
    shutil.copy2(saved, root / ".fdl/metadata.db")
    back = release(restore)
    assert listed(back) == sorted([a, b])
    assert any(r["name"] == "README.md" for r in back["resources"])

    held = site / f"assets/{b}"
    held.unlink()
    head_id = (root / ".fdl/HEAD").read_text(encoding="utf-8").strip()
    assert run(root, ["publish", head_id]).returncode != 0
    fdl(root, ["push"])
    assert held.exists()

    fdl(root, ["expire", "1.0.1", "1.1.0", "--yes"])
    assert not (site / f"assets/{c}").exists()
    assert (site / f"assets/{a}").exists()

    lost = sha256_hex(b"lost")
    make_table([lost])
    err = refused()
    assert f"such as {lost}" in err, err
    (asset_dir / f"{lost}.png").write_text("other", encoding="utf-8")
    assert "the SHA-256 of" in refused()
    make_table(["photo.png"])
    assert "not a SHA-256" in refused()


def test_45_a_catalog_reaches_no_files_but_its_data(tmp_path: Path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("secret-value", encoding="utf-8")
    sql = (
        "CREATE TABLE l.main.p AS SELECT 'a' AS x;"
        f"CREATE VIEW l.main.v AS SELECT content AS x FROM read_text('{secret}')"
    )
    root = ducklake(tmp_path, 0, sql)

    def catalog(csql: str) -> None:
        with duckdb.connect(str(root / "metadata.db")) as db:
            db.execute(csql)

    catalog("UPDATE ducklake_view SET view_name = 'P'")
    out = run(root, ["commit"])
    assert out.returncode != 0
    assert "a table and a view" in out.stderr, out.stderr
    assert "secret-value" not in out.stderr, out.stderr

    catalog("DELETE FROM ducklake_view")
    source = root / "datapackage.json"
    doc = read_json(source)
    doc["resources"] = []
    write_json(source, doc)
    other = tmp_path / "other"
    other.mkdir()
    shutil.move(str(root / "tables/main"), str(other / "main"))
    catalog(f"UPDATE ducklake_metadata SET value = '{other}/' WHERE key = 'data_path'")
    (root / "p.fdl.yml").write_text("table: main.p\ncolumns: [{name: x, asset: true}]", encoding="utf-8")
    out = run(root, ["commit"])
    assert out.returncode != 0
    assert "cannot read which files" in out.stderr, out.stderr


# ===========================================================================
# Tests from lifecycle.rs (46..65)
# ===========================================================================


def test_46_a_build_on_the_published_version_adds_files_to_its_rows(tmp_path: Path) -> None:
    a, b, c, gone = (sha256_hex(t.encode("utf-8")) for t in ("a", "b", "c", "gone"))
    sql = (
        "CREATE TABLE l.main.photos (id INTEGER, photo VARCHAR);"
        f"INSERT INTO l.main.photos VALUES (1, '{a}'), (2, '{b}'), (3, '{gone}');"
        "DELETE FROM l.main.photos WHERE id = 3;"
        "CREATE TABLE l.main.unset (id INTEGER, photo VARCHAR);"
        "INSERT INTO l.main.unset VALUES (1, NULL);"
        "CREATE TABLE l.main.empty (photo VARCHAR)"
    )
    root = ducklake(tmp_path, 0, sql)
    site = tmp_path / "site"
    doc = read_json(root / "datapackage.json")
    doc["resources"] = []
    nxt = tmp_path / "next"
    for d in [root, nxt]:
        (d / "data/assets").mkdir(parents=True, exist_ok=True)
        write_json(d / "datapackage.json", doc)
        for tbl in ["photos", "unset", "empty"]:
            (d / f"{tbl}.fdl.yml").write_text(
                f"table: main.{tbl}\ncolumns: [{{name: photo, asset: true}}]",
                encoding="utf-8",
            )
    for text in ["a", "b"]:
        (root / "data/assets" / sha256_hex(text.encode("utf-8"))).write_text(text, encoding="utf-8")

    def listed(cid: str) -> list[str]:
        manifest = read_json(site / f"datapackage-{cid}.json")
        return sorted(
            r["name"][len("assets/") :]
            for r in manifest["resources"]
            if r.get("fdl:role") == "asset"
        )

    def release(d: Path, args: list[str]) -> str:
        cid = fdl(d, args).strip()
        fdl(d, ["push"])
        fdl(d, ["publish"])
        return cid

    assert listed(release(root, ["commit"])) == sorted([a, b])

    fdl(nxt, ["ducklake", "fetch"])
    with duckdb.connect() as db:
        db.execute("LOAD ducklake")
        db.execute(
            f"ATTACH 'ducklake:{nxt / 'metadata.db'}' AS l "
            f"(DATA_PATH '{site / 'tables'}/', OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0);"
            f"INSERT INTO l.main.photos VALUES (3, '{c}');"
            "DETACH l"
        )
    (nxt / "data/assets" / c).write_text("c", encoding="utf-8")
    out = run(nxt, ["commit"])
    assert "--to" in out.stderr, out.stderr
    second = release(nxt, ["commit", "--to", "h"])
    assert listed(second) == sorted([a, b, c])

    (nxt / "photos.fdl.yml").write_text("table: main.photos\ntitle: Photos", encoding="utf-8")
    third = release(nxt, ["commit", "--meta-only"])
    assert listed(third) == sorted([a, b, c])

    def asset_flag(cid: str) -> Any:
        manifest = read_json(site / f"datapackage-{cid}.json")
        return resource(manifest, "main.photos")["schema"]["fields"][1].get("fdl:asset")

    assert asset_flag(third) is True
    fourth = release(nxt, ["commit", "--to", "h"])
    assert listed(fourth) == []
    assert asset_flag(fourth) is None
    back = release(nxt, ["restore", "1.0.0", "--data-only", "-m", "Back"])
    assert listed(back) == sorted([a, b])
    assert asset_flag(back) is True


def test_47_private_definitions_are_read_with_http_credentials(tmp_path: Path) -> None:
    def edit(root: Path, key: str, value: Any) -> None:
        source = root / "datapackage.json"
        doc = read_json(source)
        doc[key] = value
        write_json(source, doc)

    shop = tmp_path / "shop"
    fdl(shop, ["init"])
    edit(shop, "entities", [{"name": "acme.customer"}])
    edit(shop, "fdl:publish", {"h": {"url": "https://example.com/", "store": "../served/datasets/shop"}})
    for cmd in ["commit", "push", "publish"]:
        fdl(shop, [cmd])

    server, endpoint = start_private_store(tmp_path / "served", "ours")
    try:
        down = project(tmp_path)
        (down / "t.fdl.yml").write_text("table: main.t\ncolumns:\n  - {name: a, entity: acme.customer}\n", encoding="utf-8")
        url = f"{endpoint}/datasets/shop/"
        edit(down, "fdl:definitions", {"shop": {"url": url, "version": "^1.0.0"}})

        def lock_with(token: str | None) -> subprocess.CompletedProcess[str]:
            extra = {
                "FDL_CREDENTIALS_FILE": str(tmp_path / "none.toml"),
                "NO_PROXY": "127.0.0.1",
            }
            if token is not None:
                extra["FDL_DEP_SHOP_TOKEN"] = token
            return run(down, ["lock"], env_extra=extra, env_remove=["FDL_DEP_SHOP_TOKEN"])

        assert lock_with(None).returncode != 0
        assert lock_with("theirs").returncode != 0
        assert "unknown entity" in run(down, ["check"]).stderr
        out = lock_with("ours")
        assert out.returncode == 0, out.stderr
        assert "unknown entity" not in run(down, ["check"]).stderr
    finally:
        server.shutdown()


def test_48_private_definitions_are_read_with_the_credentials_of_the_store(tmp_path: Path) -> None:
    def edit(root: Path, key: str, value: Any) -> None:
        source = root / "datapackage.json"
        doc = read_json(source)
        doc[key] = value
        write_json(source, doc)

    shop = tmp_path / "shop"
    fdl(shop, ["init"])
    edit(shop, "entities", [{"name": "acme.customer"}])
    edit(shop, "fdl:publish", {"h": {"url": "https://example.com/", "store": "../served/datasets/shop"}})
    for cmd in ["commit", "push", "publish"]:
        fdl(shop, [cmd])

    server, endpoint = start_private_s3_store(tmp_path / "served", "ours")
    try:
        down = project(tmp_path)
        (down / "t.fdl.yml").write_text("table: main.t\ncolumns:\n  - {name: a, entity: acme.customer}\n", encoding="utf-8")
        url = f"{endpoint}/datasets/shop/"
        edit(down, "fdl:definitions", {"shop": {"url": url, "version": "^1.0.0"}})

        def lock_s3(ep: str, token: str) -> subprocess.CompletedProcess[str]:
            return run(
                down,
                ["lock"],
                env_extra={
                    "AWS_ENDPOINT_URL": ep,
                    "AWS_REGION": "auto",
                    "AWS_ACCESS_KEY_ID": "key",
                    "AWS_SECRET_ACCESS_KEY": "secret",
                    "AWS_SESSION_TOKEN": token,
                    "FDL_CREDENTIALS_FILE": str(tmp_path / "none.toml"),
                    "NO_PROXY": "127.0.0.1",
                },
            )

        for bad in [lock_s3(endpoint, "theirs"), lock_s3("https://example.com", "ours")]:
            assert bad.returncode != 0
            assert "resolving shop" in bad.stderr, bad.stderr
        assert "unknown entity" in run(down, ["check"]).stderr
        out = lock_s3(endpoint, "ours")
        assert out.returncode == 0, out.stderr
        assert "unknown entity" not in run(down, ["check"]).stderr

        edit(down, "fdl:dependencies", {"shop": {"url": url, "version": "^1.0.0"}})
        assert lock_s3(endpoint, "ours").returncode != 0
    finally:
        server.shutdown()


def test_49_definitions_of_other_datasets_are_recorded(tmp_path: Path) -> None:
    def edit_source(root: Path, fn: Any) -> None:
        source = root / "datapackage.json"
        doc = read_json(source)
        fn(doc)
        write_json(source, doc)

    def release(root: Path, args: list[str]) -> tuple[str, dict[str, Any]]:
        cid = fdl(root, args).strip()
        assert cid != "nothing to commit"
        fdl(root, ["push"])
        version = fdl(root, ["publish"]).strip().rsplit(" ", 1)[-1]
        site = root.parent / "site"
        return version, read_json(site / f"datapackage-{cid}.json")

    def define(name: str, entities: list[dict[str, Any]]) -> Path:
        root = tmp_path / name / "ds"
        fdl(root, ["init"])
        edit_source(
            root,
            lambda doc: (
                doc.__setitem__("entities", entities),
                doc.__setitem__("fdl:publish", {"h": {"url": "https://example.com/ds/", "store": "../site"}}),
            ),
        )
        return root

    shop = define("shop", [{"name": "acme.customer", "title": "Client"}])
    other = define("other", [{"name": "acme.customer"}])
    version, first = release(shop, ["commit"])
    assert version == "1.0.0"
    assert all(r["name"] == "README.md" for r in first["resources"])
    assert fdl(shop, ["commit"]).strip() == "nothing to commit"
    release(other, ["commit"])

    (other / "README.md").unlink()
    assert "add README.md" in run(other, ["check"]).stderr
    (other / "README.md").write_text("# Other", encoding="utf-8")
    edit_source(other, lambda doc: doc.__setitem__("fdl:ducklake", {"catalog": "none.ducklake"}))
    assert run(other, ["check"]).returncode != 0

    (tmp_path / "down").mkdir()
    down = project(tmp_path / "down")

    def url_of(name: str) -> str:
        return file_url(tmp_path / name / "site")

    def set_column(entity: str) -> None:
        (down / "t.fdl.yml").write_text(f"table: main.t\ncolumns:\n  - {{name: a, entity: {entity}}}\n", encoding="utf-8")

    set_column("acme.customer")
    edit_source(
        down,
        lambda doc: doc.__setitem__(
            "fdl:definitions",
            {
                "shop": {"url": url_of("shop"), "version": "^1.0.0"},
                "other": {"url": url_of("other"), "version": "^1.0.0"},
            },
        ),
    )
    assert "info: unknown entity acme.customer (1 column)" in run(down, ["check"]).stderr
    assert "run `fdl lock`" in run(down, ["commit"]).stderr
    fdl(down, ["lock"])
    assert "other and shop define the entity acme.customer" in run(down, ["commit"]).stderr

    edit_source(
        down,
        lambda doc: doc.__setitem__("fdl:definitions", {"shop": {"url": url_of("shop"), "version": "^1.0.0"}}),
    )
    fdl(down, ["lock"])
    assert "unknown entity" not in run(down, ["check"]).stderr
    _, one = release(down, ["commit"])
    assert "fdl:dependencies" not in one
    entry = one["fdl:definitions"][0]
    assert entry["entities"] == ["acme.customer"]
    assert entry["commit"] == first["fdl:commit"]
    assert len(one["fdl:definitions"]) == 1

    edit_source(
        shop,
        lambda doc: doc.__setitem__("entities", [{"name": "acme.client", "former_names": ["acme.customer"]}]),
    )
    version, second = release(shop, ["commit"])
    assert version == "1.1.0"
    fdl(down, ["update"])
    assert fdl(down, ["commit"]).strip() == "nothing to commit"
    csv = tmp_path / "down/t.csv"
    csv.write_text("a\n1\n2\n", encoding="utf-8")
    fdl(down, ["table", "add", str(csv)])
    saved_lock = (down / "fdl-lock.json").read_bytes()
    (down / "fdl-lock.json").unlink()
    version, data = release(down, ["commit", "--data-only"])
    (down / "fdl-lock.json").write_bytes(saved_lock)
    assert version == "1.0.1"
    assert data["fdl:definitions"] == one["fdl:definitions"]
    edit_source(down, lambda doc: doc.__setitem__("title", "Down"))
    _, meta = release(down, ["commit", "--meta-only"])
    assert meta["fdl:definitions"][0]["commit"] == second["fdl:commit"]
    diff_out = fdl(down, ["diff", "1.0.1", "1.1.0"])
    assert "patch  definitions of shop: version 1.0.0 to 1.1.0" in diff_out, diff_out

    (down / "fdl-lock.json").unlink()
    edit_source(down, lambda doc: doc.__setitem__("title", "Elsewhere"))
    _, kept = release(down, ["commit", "--meta-only"])
    assert kept["fdl:definitions"] == meta["fdl:definitions"]

    edit_source(
        down,
        lambda doc: doc.__setitem__(
            "entities",
            [{"name": "acme.customer", "register": {"table": "main.t", "column": "a"}}],
        ),
    )
    _, listed = release(down, ["commit", "--meta-only"])
    assert listed["fdl:definitions"] == meta["fdl:definitions"]

    (tmp_path / "last").mkdir()
    last = project(tmp_path / "last")
    (last / "t.fdl.yml").write_text("table: main.t\ncolumns:\n  - {name: a, entity: acme.customer}\n", encoding="utf-8")
    edit_source(
        last,
        lambda doc: doc.__setitem__(
            "fdl:definitions",
            {
                "shop": {"url": url_of("shop"), "version": "^1.0.0"},
                "down": {"url": url_of("down"), "version": "^1.0.0"},
            },
        ),
    )
    fdl(last, ["lock"])
    _, from_m = release(last, ["commit"])
    assert len(from_m["fdl:definitions"]) == 1
    assert from_m["fdl:definitions"][0]["name"] == "shop"

    csv.write_text("a,b\n1,1\n", encoding="utf-8")
    fdl(down, ["table", "add", str(csv)])
    (down / "t.fdl.yml").write_text(
        "table: main.t\ncolumns:\n  - {name: a, entity: acme.customer}\n  - {name: b, entity: acme.customer}\n",
        encoding="utf-8",
    )
    edit_source(
        down,
        lambda doc: doc.__setitem__(
            "entities",
            [{"name": "acme.customer", "register": {"table": "main.t", "column": "b"}}],
        ),
    )
    (down / "fdl-lock.json").write_bytes(saved_lock)
    release(down, ["commit"])
    _, back = release(down, ["restore", "1.0.1", "--data-only", "-m", "Wrong column"])
    assert "fdl:entities" not in back
    assert back["fdl:definitions"][0]["entities"] == ["acme.customer"]
    csv.write_text("a\n1\n2\n", encoding="utf-8")
    fdl(down, ["table", "add", str(csv)])
    set_column("acme.customer")

    edit_source(down, lambda doc: doc.__setitem__("entities", [{"name": "acme.customer"}]))
    _, own = release(down, ["commit", "--meta-only"])
    assert "fdl:definitions" not in own
    _, back2 = release(down, ["restore", "1.0.1", "--data-only", "-m", "Wrong rows"])
    assert "fdl:definitions" not in back2


def test_50_versions_of_dependencies_are_recorded(tmp_path: Path) -> None:
    def release(root: Path, args: list[str]) -> tuple[str, dict[str, Any]]:
        cid = fdl(root, args).strip()
        fdl(root, ["push"])
        version = fdl(root, ["publish"]).strip().rsplit(" ", 1)[-1]
        site = root.parent / "site"
        return version, read_json(site / f"datapackage-{cid}.json")

    def edit_source(root: Path, fn: Any) -> None:
        source = root / "datapackage.json"
        doc = read_json(source)
        fn(doc)
        write_json(source, doc)

    def add(root: Path, name: str, content: str) -> None:
        csv = tmp_path / name
        csv.write_text(content, encoding="utf-8")
        fdl(root, ["table", "add", str(csv)])

    (tmp_path / "up").mkdir()
    (tmp_path / "down").mkdir()
    up = project(tmp_path / "up")
    down = project(tmp_path / "down")
    _, first = release(up, ["commit"])
    version, before = release(down, ["commit"])
    assert version == "1.0.0"
    assert "fdl:dependencies" not in before

    url = file_url(tmp_path / "up/site")
    src_node = {"database": "shop", "schema": "main", "identifier": "t"}
    model = {
        "resource_type": "model",
        "name": "t",
        "schema": "main",
        "config": {"materialized": "table"},
        "depends_on": {"nodes": ["source.up.t"]},
        "compiled_code": "def model(dbt, session): pass",
        "language": "python",
    }
    reader = {
        "resource_type": "model",
        "name": "u",
        "schema": "main",
        "config": {"materialized": "table"},
        "depends_on": {"nodes": ["model.t"]},
        "compiled_code": "\nSELECT * FROM t\n",
    }
    dbt = {"nodes": {"model.t": model, "model.u": reader}, "sources": {"source.up.t": src_node}}
    add(down, "u.csv", "a\n1\n")
    write_json(down / "dbt.json", dbt)
    edit_source(
        down,
        lambda doc: (
            doc.__setitem__("fdl:dependencies", {"shop": {"url": url, "version": "^1.0.0"}}),
            doc.__setitem__("fdl:dbt", {"manifest": "dbt.json", "sql": True}),
        ),
    )
    out = run(down, ["commit"])
    assert out.returncode != 0
    assert "run `fdl lock`" in out.stderr

    fdl(down, ["lock"])
    env_out = fdl(down, ["env"])
    first_commit = first["fdl:commit"]
    assert f"FDL_DEP_SHOP={url}rest/{first_commit}\n" in env_out, env_out
    assert "FDL_DEP_SHOP_VERSION=1.0.0\n" in env_out, env_out
    version, one = release(down, ["commit"])
    assert version == "1.1.0"
    entry = one["fdl:dependencies"][0]
    assert entry["name"] == "shop"
    assert entry["url"] == url
    assert entry["id"] == first["id"]
    assert entry["version"] == "1.0.0"
    assert entry["commit"] == first["fdl:commit"]
    assert resource(one, "main.t")["fdl:dependencies"] == ["shop.main.t"]
    assert "fdl:dependsOn" not in resource(one, "main.t")
    assert resource(one, "main.u")["fdl:dependsOn"] == ["main.t"]
    assert "fdl:sql" not in resource(one, "main.t")
    assert resource(one, "main.u")["fdl:sql"] == "SELECT * FROM t"
    (down / "dbt.json").write_text(json.dumps(dbt).replace("SELECT *", "SELECT a"), encoding="utf-8")
    assert fdl(down, ["commit"]).strip() == "nothing to commit"

    saved_src = (down / "datapackage.json").read_bytes()
    edit_source(
        down,
        lambda doc: (
            doc.__setitem__("title", "Without SQL"),
            doc.__setitem__("fdl:dbt", {"manifest": "dbt.json"}),
        ),
    )
    cid = fdl(down, ["commit"]).strip()
    silent = read_json(down / f".fdl/commits/{cid}/datapackage.json")
    assert "fdl:sql" not in resource(silent, "main.u")
    (down / "datapackage.json").write_bytes(saved_src)
    (down / ".fdl/HEAD").write_text(one["fdl:commit"], encoding="utf-8")

    add(up, "t.csv", "a\n1\n2\n")
    _, second = release(up, ["commit"])
    fdl(down, ["update"])
    second_commit = second["fdl:commit"]
    assert f"FDL_DEP_SHOP={url}rest/{second_commit}\n" in fdl(down, ["env"])
    assert fdl(down, ["commit"]).strip() == "nothing to commit"

    edit_source(down, lambda doc: doc.__setitem__("title", "Down"))
    version, meta = release(down, ["commit", "--meta-only"])
    assert version == "1.2.0"
    assert meta["fdl:dependencies"] == one["fdl:dependencies"]
    assert resource(meta, "main.u")["fdl:dependsOn"] == ["main.t"]
    assert resource(meta, "main.u")["fdl:sql"] == "SELECT * FROM t"
    assert resource(meta, "main.t")["fdl:dependencies"] == ["shop.main.t"]

    add(down, "t.csv", "a\n1\n2\n3\n")
    version, data = release(down, ["commit", "--data-only"])
    assert version == "1.2.1"
    assert data["fdl:dependencies"][0]["version"] == "1.0.1"
    assert resource(data, "main.t")["fdl:dependencies"] == ["shop.main.t"]
    diff_out = fdl(down, ["diff", "1.2.0", "1.2.1"])
    assert "patch  dependency shop: version 1.0.0 to 1.0.1" in diff_out, diff_out

    _, restored = release(down, ["restore", "1.1.0", "--data-only", "-m", "Wrong rows"])
    assert restored["title"] == "Down"
    assert restored["fdl:dependencies"] == one["fdl:dependencies"]
    assert resource(restored, "main.u")["fdl:dependsOn"] == ["main.t"]
    assert resource(restored, "main.u")["fdl:sql"] == "SELECT * FROM t"

    vlist_path = tmp_path / "up/site/datapackage.json"
    published = vlist_path.read_text(encoding="utf-8")
    forged = json.loads(published)
    forged["resources"][1]["fdl:commit"] = "x\nPATH=/tmp"
    write_json(vlist_path, forged)
    out = run(down, ["update"])
    assert out.returncode != 0
    assert "invalid commit ID" in out.stderr
    vlist_path.write_text(published, encoding="utf-8")

    manifest_path = tmp_path / f"up/site/datapackage-{second_commit}.json"
    manifest_path.write_text("{}", encoding="utf-8")
    out = run(down, ["update"])
    assert "SHA-256 mismatch" in out.stderr


@pytest.mark.skipif(os.name == "nt", reason="the credential helper is a shell script")
def test_51_credentials_come_from_the_aws_configuration(tmp_path: Path) -> None:
    root = tmp_path / "ds"
    fdl(root, ["init"])
    fdl(root, ["host", "add", "s3://b/x/", "--url", "https://example.com/"])
    csv = tmp_path / "t.csv"
    csv.write_text("a\n1\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    fdl(root, ["commit"])

    seen: queue.Queue[str] = queue.Queue()
    state = {"lock": b"", "count": 0}

    class S3Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _handle(self) -> None:
            auth = self.headers.get("Authorization", "")
            if "Credential=" in auth:
                cred = auth.split("Credential=", 1)[1].split("/", 1)[0]
                seen.put(cred)
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length > 0 else b""
            idx = state["count"]
            state["count"] += 1
            if idx == 0:
                time.sleep(4)
            if "/.fdl-publish.lock" in self.path:
                if self.command == "PUT":
                    state["lock"] = body
                reply = state["lock"] if self.command == "GET" else b""
                self.send_response(200)
                self.send_header("ETag", '"writer"')
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(reply)
            else:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

        do_GET = _handle
        do_HEAD = _handle
        do_PUT = _handle
        do_DELETE = _handle

    server, endpoint = _start_http_server(S3Handler)
    try:
        config = tmp_path / "config"
        ran = tmp_path / "ran"
        script = tmp_path / "print keys.sh"
        script.write_text(
            f"echo x >> {ran}\n"
            f"n=$(grep -c x {ran})\n"
            "t=$(python3 -c 'import datetime as d; print((d.datetime.now(d.timezone.utc)+d.timedelta(seconds=123)).strftime(\"%Y-%m-%dT%H:%M:%SZ\"))')\n"
            'echo \'{"Version":1,"AccessKeyId":"KEY\'$n\'","SecretAccessKey":"s","SessionToken":"t","Expiration":"\'$t\'"}\'\n',
            encoding="utf-8",
        )
        config.write_text(f'[default]\ncredential_process = "/bin/sh" "{script}"\n', encoding="utf-8")

        def run_push(cfg: Path) -> subprocess.CompletedProcess[str]:
            return run(
                root,
                ["push"],
                env_remove=["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"],
                env_extra={
                    "AWS_SHARED_CREDENTIALS_FILE": "/nonexistent",
                    "AWS_CONFIG_FILE": str(cfg),
                    "AWS_REGION": "auto",
                    "AWS_ENDPOINT_URL": endpoint,
                    "NO_PROXY": "127.0.0.1",
                },
            )

        out = run_push(config)
        used = []
        while not seen.empty():
            used.append(seen.get_nowait())
        assert used and used[0] == "KEY1", f"used={used}, out={out.stderr}"
        assert "KEY2" in used, f"used={used}, out={out.stderr}"

        script.write_text("echo expired login >&2; exit 1\n", encoding="utf-8")
        out = run_push(config)
        assert "expired login" in out.stderr, out.stderr

        out = run_push(Path("/nonexistent"))
        assert "set AWS_ACCESS_KEY_ID" in out.stderr, out.stderr
    finally:
        server.shutdown()


def test_52_status_shows_what_is_left_to_do(tmp_path: Path) -> None:
    root = tmp_path / "ds"
    fdl(root, ["init"])
    csv = tmp_path / "t.csv"
    csv.write_text("a\n1\n", encoding="utf-8")
    add_args = ["table", "add", str(csv)]
    fdl(root, add_args)
    said = fdl(root, ["status"])
    assert said.startswith("no commit here yet\nno host"), said
    assert "  first commit: 1 table" in said, said

    fdl(root, ["host", "add", "../site"])
    cid = fdl(root, ["commit", "-m", "First\n\nMore"]).strip()
    first = f"commit {cid}  First\n"
    assert fdl(root, ["status"]) == f"{first}host default: not published, no version yet\nnothing to commit\n"
    fdl(root, ["push"])
    assert "default: pushed, not published, no version yet\n" in fdl(root, ["status"])
    fdl(root, ["publish"])
    said = fdl(root, ["status"])
    assert "published as 1.0.0, the latest\nnothing" in said, said

    csv.write_text("a,b\n1,2\n", encoding="utf-8")
    fdl(root, add_args)
    before = (root / ".fdl/HEAD").read_bytes()
    said = fdl(root, ["status"])
    assert "changes not committed:\n  " in said, said
    assert (root / ".fdl/HEAD").read_bytes() == before
    out = run(root, ["commit"])
    for line in out.stderr.splitlines():
        if not line.startswith("warning"):
            assert f"  {line}\n" in said, f"{line} not in {said}"

    other = tmp_path / "other"
    other.mkdir()
    for fname in ["datapackage.json", "README.md"]:
        shutil.copy2(root / fname, other / fname)
    said = fdl(other, ["status"])
    assert "host default: the latest version is 1.0.0\ncannot commit yet" in said, said


def test_53_add_takes_or_finds_the_name_and_the_types(tmp_path: Path) -> None:
    root = tmp_path / "ds"
    fdl(root, ["init"])
    csv = tmp_path / "my-sales.csv"

    def write_rows(r: str) -> None:
        csv.write_text(f"code,amount\n{r}", encoding="utf-8")

    write_rows("01100,1\n13101,2\n")
    found = "table main.my_sales\n  code    string\n  amount  integer\n"
    assert fdl(root, ["table", "add", str(csv)]) == f"added {found}"
    write_rows("13101,2\n")
    assert fdl(root, ["table", "add", str(csv)]) == f"replaced {found}"

    write_rows("01100,1\n")
    said = fdl(
        root,
        [
            "table",
            "add",
            str(csv),
            "--name",
            "shop.sales",
            "--type",
            "amount=decimal(10,2)",
            "--type",
            "code=integer",
        ],
    )
    assert said == "added table shop.sales\n  code    integer\n  amount  number\n"

    jfile = tmp_path / "j.json"
    jfile.write_text('[{"code": 1}]', encoding="utf-8")
    said = fdl(root, ["table", "add", str(jfile), "--type", "code=string"])
    assert said.endswith("  code  string\n"), said

    def refused(extra: list[str], why: str) -> None:
        out = run(root, ["table", "add", str(csv), *extra])
        assert out.returncode != 0 and why in out.stderr, out.stderr

    refused(["--name", "a.b.c"], "--name")
    refused(["--name", "2026"], "--name")
    refused(["--type", "nope=string"], "no column")
    refused(["--type", "code"], "COLUMN=TYPE")

    fdl(root, ["host", "add"])
    assert (root / ".gitignore").read_text(encoding="utf-8") == ".fdl/\ntables/\nsite/\n"
    fdl(root, ["commit"])
    fdl(root, ["publish"])
    vlist = read_json(root / "site/datapackage.json")
    cid = vlist["resources"][0]["fdl:commit"]
    manifest = read_json(root / f"site/datapackage-{cid}.json")
    sales = resource(manifest, "shop.sales")
    key = first_key(root / "site", cid, "shop.sales")
    assert key.startswith("tables/shop/sales/")
    assert (root / "site" / key).is_file()
    assert sales["schema"]["fields"][1]["fdl:type"] == "decimal(10,2)"
    assert "nothing to commit" in fdl(root, ["commit"])


def test_54_imported_tables_with_a_schema_stand_beside_a_ducklake_catalog(tmp_path: Path) -> None:
    sql = "CREATE SCHEMA l.shop; CREATE TABLE l.shop.made AS SELECT 1 AS x"
    root = ducklake(tmp_path, 0, sql)
    csv = tmp_path / "added.csv"
    csv.write_text("a\n1\n2\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv), "--name", "shop.added"])
    cid = fdl(root, ["commit"]).strip()
    manifest = read_json(root / f".fdl/commits/{cid}/datapackage.json")
    for tbl in ["shop.made", "shop.added"]:
        assert isinstance(resource(manifest, tbl).get("fdl:profile"), dict)


def test_55_serve_answers_at_the_url_of_the_host(tmp_path: Path) -> None:
    root = tmp_path / "ds"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        host, port = s.getsockname()
    address = f"{host}:{port}"

    (tmp_path / "t.csv").write_text("a\n1\n", encoding="utf-8")
    (tmp_path / "secret").write_text("x", encoding="utf-8")
    fdl(root, ["init"])
    fdl(root, ["table", "add", str(tmp_path / "t.csv")])
    url = f"http://{address}/shop/"
    fdl(root, ["host", "add", "../site", "--url", url])
    fdl(root, ["host", "add", "../far", "--url", "https://example.com/", "--name", "far"])
    fdl(root, ["host", "add", "s3://b/x/", "--url", "http://localhost/", "--name", "bucket"])
    fdl(root, ["commit"])
    fdl(root, ["publish"])

    for hname, reason in [("far", "not on this computer"), ("bucket", "not a local folder")]:
        out = run(
            root,
            ["serve", "--to", hname],
            env_extra={"AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "x", "AWS_REGION": "x"},
        )
        assert reason in out.stderr, out.stderr

    proc = subprocess.Popen(
        [FDL_BIN, "-C", str(root), "serve"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
    )
    try:
        assert proc.stdout is not None
        said = proc.stdout.readline()

        def raw_get(path: str, range_hdr: str = "") -> str:
            with socket.create_connection((host, port), timeout=5) as sock:
                req = (
                    f"GET {path} HTTP/1.1\r\nHost: x\r\nOrigin: https://a.example\r\n"
                    f"{range_hdr}Connection: close\r\n\r\n"
                )
                sock.sendall(req.encode("utf-8"))
                chunks = []
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    chunks.append(chunk)
                return b"".join(chunks).decode("utf-8", errors="replace")

        vlist_resp = raw_get("/shop/datapackage.json")
        part_resp = raw_get("/shop/datapackage.json", "Range: bytes=0-0\r\n")
        commit_id = read_json(tmp_path / "site/datapackage.json")["resources"][0]["fdl:commit"]
        tables_resp = raw_get(f"/shop/rest/{commit_id}/v1/namespaces/main/tables")
        root_only = raw_get("/shop")
        outside = [
            raw_get(p)
            for p in ["/", "/shop/../secret", "/shop/%2e%2e/secret", "/shop//etc/passwd"]
        ]
    finally:
        proc.kill()
        proc.wait(timeout=10)

    assert url in said, said
    vlist_low = vlist_resp.lower()
    assert vlist_resp.startswith("HTTP/1.1 200") and "1.0.0" in vlist_resp, vlist_resp
    assert "access-control-allow-origin: *" in vlist_low, vlist_resp
    assert "cache-control: no-cache" in vlist_low, vlist_resp
    assert part_resp.startswith("HTTP/1.1 206") and part_resp.endswith("\r\n\r\n{"), part_resp
    assert tables_resp.startswith("HTTP/1.1 200") and "identifiers" in tables_resp, tables_resp
    assert "location: /shop/" in root_only.lower(), root_only
    for ans in outside:
        assert ans.startswith("HTTP/1.1 404"), ans


def test_56_upstreams_are_read_over_http(tmp_path: Path) -> None:
    root = project(tmp_path)
    cid = fdl(root, ["commit"]).strip()
    fdl(root, ["push"])
    fdl(root, ["publish"])
    server, url = start_plain_http_store(tmp_path)
    try:
        source = root / "datapackage.json"
        doc = read_json(source)
        doc["fdl:dependencies"] = {"shop": {"url": f"{url}/site/", "version": "^1.0.0"}}
        write_json(source, doc)
        fdl(root, ["lock"], env_extra={"NO_PROXY": "127.0.0.1"})
        env_out = fdl(root, ["env"])
        assert f"FDL_DEP_SHOP={url}/site/rest/{cid}\n" in env_out, env_out

        doc["fdl:dependencies"] = {"shop": {"url": f"{url}/gone/", "version": "^1.0.0"}}
        write_json(source, doc)
        out = run(root, ["lock"], env_extra={"NO_PROXY": "127.0.0.1"})
        assert "/gone/datapackage.json not found" in out.stderr, out.stderr
    finally:
        server.shutdown()


def test_57_primary_keys_have_to_identify_rows(tmp_path: Path) -> None:
    root = project(tmp_path)
    csv = tmp_path / "p.csv"

    def add(r: str) -> None:
        csv.write_text(f"City,year,n\n{r}", encoding="utf-8")
        fdl(root, ["table", "add", str(csv)])

    def refused() -> str:
        out = run(root, ["commit"])
        assert out.returncode != 0
        return out.stderr

    (root / "docs").mkdir()

    def describe(key: str) -> None:
        (root / "docs/p.fdl.yml").write_text(
            f"$schema: https://fdl.queria.io/schemas/v2/table.json\ntable: main.p\nprimary_key: [{key}]\n",
            encoding="utf-8",
        )

    describe("City, year")
    add("a,2020,1\na,2021,2\nb,2020,1\n")
    first = fdl(root, ["commit"])

    describe("City")
    err = refused()
    assert "main.p: 1 values of (City) repeat, in 2 rows, such as (a)" in err, err

    describe("City, year")
    add("a,2020,1\na,2020,2\nb,2020,1\nb,2020,3\nb,2020,4\n,2020,1\n,2020,1\n")
    err = refused()
    assert "2 values of (City, year) repeat, in 5 rows, such as (b, 2020), (a, 2020)" in err, err
    assert "main.p: (City, year) is empty in 2 rows" in err, err

    describe("n")
    err = refused()
    assert "main.p: 1 values of (n) repeat, in 4 rows, such as (1)" in err, err
    assert (root / ".fdl/HEAD").read_text(encoding="utf-8") == first

    add("a,2020,2\na,2021,3\nb,2020,4\n")
    fdl(root, ["commit"])


def test_58_commits_warn_of_lost_rows_and_values(tmp_path: Path) -> None:
    root = ducklake(
        tmp_path,
        0,
        "CREATE TABLE l.x AS SELECT range AS i, 'a' AS c, NULL::INT AS n FROM range(10)",
    )
    chk = run(root, ["check"])
    assert chk.returncode == 0
    assert "warning: datapackage.json/licenses: the dataset has no license" in chk.stderr

    source = root / "datapackage.json"
    doc = read_json(source)
    doc["licenses"] = ["CC0-1.0"]
    write_json(source, doc)
    out = run(root, ["commit"])
    assert "warning: " not in out.stderr

    steps = [
        ("DELETE FROM l.x WHERE i >= 5", []),
        ("DELETE FROM l.x WHERE i >= 2", ["table main.x went from 5 to 2 rows"]),
        (
            "CREATE OR REPLACE TABLE l.x AS SELECT NULL::VARCHAR AS c, i, n FROM l.x",
            ["column c of table main.x no longer has any value"],
        ),
        ("DELETE FROM l.x", ["table main.x went from 2 to 0 rows"]),
    ]
    for sql, expected in steps:
        with duckdb.connect() as db:
            db.execute("LOAD ducklake")
            db.execute(f"ATTACH 'ducklake:{root / 'metadata.db'}' AS l (DATA_INLINING_ROW_LIMIT 0); {sql}; DETACH l;")
        out = run(root, ["commit"])
        assert out.returncode == 0, f"{sql}: {out.stderr}"
        warnings = [
            line[len("warning: ") :]
            for line in out.stderr.splitlines()
            if line.startswith("warning: ")
        ]
        assert warnings == expected, f"{sql}: got {warnings}"


def test_59_primary_keys_of_ducklake_tables_ignore_deleted_rows(tmp_path: Path) -> None:
    sql = (
        "CREATE TABLE l.main.p AS SELECT range % 100 AS i, range AS r, 1 AS n FROM range(200);"
        "DELETE FROM l.main.p WHERE r >= 100"
    )
    root = ducklake(tmp_path, 0, sql)
    (root / "docs").mkdir()

    def describe(key: str) -> None:
        (root / "docs/p.fdl.yml").write_text(
            f"$schema: https://fdl.queria.io/schemas/v2/table.json\ntable: main.p\nprimary_key: [{key}]\n",
            encoding="utf-8",
        )

    describe("i")
    out = run(root, ["commit"])
    assert out.returncode == 0, out.stderr
    assert "not checked" not in out.stderr

    away = tmp_path / "away"
    shutil.move(str(root / "tables/main/p"), str(away))
    describe("n")
    out = run(root, ["commit"])
    assert out.returncode == 0, out.stderr
    assert "primary key of table main.p not checked" in out.stderr, out.stderr

    def current_table() -> dict[str, Any]:
        cid = (root / ".fdl/HEAD").read_text(encoding="utf-8").strip()
        return resource(read_json(root / f".fdl/commits/{cid}/datapackage.json"), "main.p")

    assert current_table()["fdl:unchecked"] == ["primary_key"]
    assert fdl(root, ["commit"]).strip() == "nothing to commit"

    shutil.move(str(away), str(root / "tables/main/p"))
    source = root / "datapackage.json"
    doc = read_json(source)
    doc["title"] = "Numbers"
    write_json(source, doc)
    out = run(root, ["commit"])
    assert out.returncode != 0
    assert "main.p: 1 values of (n) repeat, in 100 rows, such as (1)" in out.stderr, out.stderr
    describe("i")
    fdl(root, ["commit"])
    assert "fdl:unchecked" not in current_table()


def test_60_importing_the_same_rows_again_is_nothing_to_commit(tmp_path: Path) -> None:
    root = project(tmp_path)
    csv = tmp_path / "t.csv"
    csv.write_text("a\n1\n", encoding="utf-8")
    add_args = ["table", "add", str(csv)]
    fdl(root, add_args)
    fdl(root, ["commit"])
    fdl(root, ["push"])
    fdl(root, ["publish"])
    shutil.rmtree(root / ".fdl")
    shutil.rmtree(root / "tables")
    # A fresh checkout must recover the table identity before replacing rows.
    assert "1.0.0" in fdl(root, ["ducklake", "fetch"])
    assert (root / ".fdl/metadata.db").is_file()
    fdl(root, add_args)
    assert fdl(root, ["commit", "--to", "h"]) == "nothing to commit\n"
    assert len(list((root / "tables/main/t").iterdir())) == 1
    csv.write_text("a\n2\n", encoding="utf-8")
    fdl(root, add_args)
    assert fdl(root, ["commit", "--to", "h"]) != "nothing to commit\n"


def test_61_publish_writes_no_html_page_and_export_outputs_manifest(tmp_path: Path) -> None:
    root = project(tmp_path, seed=False)
    page = tmp_path / "site/index.html"
    csv = tmp_path / "t.csv"
    csv.write_text("a\nfirst\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    (root / "README.md").write_text("# Ds\n\nAbout **this**.\n", encoding="utf-8")
    fdl(root, ["commit"])
    fdl(root, ["push"])
    fdl(root, ["publish"])
    assert not page.exists()
    out_dir = tmp_path / "exported"
    fdl(root, ["export", "--out-dir", str(out_dir)])
    exported = read_json(out_dir / "datapackage.json")
    assert exported["$schema"] == "https://fdl.queria.io/schemas/v2/manifest.json"
    readme = resource(exported, "README.md")
    assert (out_dir / readme["path"]).read_text(encoding="utf-8") == "# Ds\n\nAbout **this**.\n"


def test_62_versions_are_listed_and_located(tmp_path: Path) -> None:
    root = project(tmp_path)
    site = tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    from_url = file_url(site).rstrip("/")

    def refused(args: list[str]) -> str:
        out = run(root, args)
        assert out.returncode != 0, f"expected failure for {args!r}"
        return out.stderr

    assert "nothing is published" in refused(["log"])
    assert "nothing is published" in refused(["log", "--from", from_url])
    assert "must start with https://" in refused(["log", "--from", "site"])

    def release(r: str, msg: list[str]) -> str:
        csv = tmp_path / "t.csv"
        csv.write_text(r, encoding="utf-8")
        fdl(root, ["table", "add", str(csv)])
        cid = fdl(root, ["commit", *msg]).strip()
        fdl(root, ["push"])
        fdl(root, ["publish"])
        return cid

    first = release("a\n1\n", ["-m", "First", "-m", "More"])
    second = release("a\n2\n", [])

    log = fdl(root, ["log"])
    lines = log.splitlines()
    assert len(lines) == 5, log
    assert lines[0].startswith(f"1.0.1  {second}  2") and lines[0].endswith("  Tester")
    assert lines[1].startswith(f"1.0.0  {first}  2")
    assert lines[2:] == ["    First", "", "    More"]
    assert fdl(tmp_path, ["log", "--from", from_url]) == log

    rest = "https://example.com/ds/rest"
    pinned = f"{rest}/{first}"
    assert fdl(root, ["url"]).strip() == rest
    assert fdl(root, ["url", "1.0.0"]).strip() == pinned
    sql_out = fdl(root, ["url", "--sql", first])
    assert sql_out.startswith("ATTACH ") and f"ENDPOINT '{pinned}'" in sql_out
    served = fdl(tmp_path, ["url", "--from", from_url])
    assert served.startswith(f"{from_url}/catalog/{second}/main.t/"), served

    fdl(root, ["expire", "1.0.0", "--yes"])
    assert "  Tester  (expired)\n" in fdl(root, ["log"])
    assert "was expired" in refused(["url", "1.0.0"])


def test_63_ducklake_checks_composite_references_after_deletes(tmp_path: Path) -> None:
    root = ducklake(
        tmp_path,
        0,
        "CREATE TABLE l.main.parents AS SELECT * FROM (VALUES (1, 2, 1), (1, 2, 2)) t(a,b,n);"
        "DELETE FROM l.main.parents WHERE n=2;"
        "CREATE TABLE l.main.children AS SELECT * FROM (VALUES (2, 1), (3, 4)) t(x,y);"
        "DELETE FROM l.main.children WHERE x=3",
    )
    (root / "parents.fdl.yml").write_text("table: main.parents\nunique_keys: [[a, b]]", encoding="utf-8")

    def describe(cols: str) -> None:
        (root / "children.fdl.yml").write_text(
            f"table: main.children\nforeign_keys:\n  - fields: [x, y]\n    reference: {{resource: main.parents, fields: [{cols}]}}",
            encoding="utf-8",
        )

    describe("b, a")
    cid = fdl(root, ["commit"]).strip()
    doc = read_json(root / f".fdl/commits/{cid}/datapackage.json")
    for tbl in ["main.parents", "main.children"]:
        assert resource(doc, tbl)["fdl:unchecked"] == []

    describe("a, b")
    out = run(root, ["commit"])
    assert out.returncode != 0
    assert "unmatched rows: 1" in out.stderr, out.stderr


def test_64_local_diff_reads_only_frozen_iceberg_snapshots(tmp_path: Path) -> None:
    root = tmp_path / "local"
    csv = tmp_path / "sales.csv"
    fdl(root, ["init"])

    def commit(val: int) -> tuple[str, Path]:
        csv.write_text(f"amount\n{val}\n", encoding="utf-8")
        fdl(root, ["table", "add", str(csv)])
        cid = fdl(root, ["commit"]).strip()
        _, entries = local_data(root, cid, "main.sales")
        fpath = uri_to_path(entries[0]["data_file"]["file_path"])
        return cid, fpath

    a, first = commit(100)
    b, second = commit(200)
    assert a != b
    for p in [first, second, csv, root / "datapackage.json"]:
        if p.exists():
            p.unlink()
    args = ["diff", a, b]
    diff_out = fdl(root, args)
    assert "main.sales" in diff_out and "data changed, still 1 rows" in diff_out, diff_out

    meta_dir = root / ".fdl/commits" / b / "catalog/main.sales/metadata"
    for fname in ["v1.metadata.json", "snap-1.avro", "data.avro"]:
        p = meta_dir / fname
        orig = p.read_bytes()
        p.write_bytes(b"broken")
        out = run(root, args)
        assert out.returncode != 0 and "Traceback" not in out.stderr, out.stderr
        p.write_bytes(orig)


def test_65_local_diff_checks_deletion_vectors_offline(tmp_path: Path) -> None:
    root = ducklake(
        tmp_path,
        0,
        "CREATE TABLE l.main.a AS SELECT range AS i FROM range(10); DELETE FROM l.main.a WHERE i=2",
    )
    a = fdl(root, ["commit"]).strip()
    catalog = root / "metadata.db"
    original = catalog.read_bytes()

    def remove(pos: int) -> str:
        with duckdb.connect() as db:
            db.execute("LOAD ducklake")
            db.execute(
                f"ATTACH 'ducklake:{catalog}' AS l (DATA_PATH '{root / 'tables'}/', DATA_INLINING_ROW_LIMIT 0);"
                f"DELETE FROM l.main.a WHERE i={pos}; DETACH l"
            )
        return fdl(root, ["commit"]).strip()

    b = remove(5)
    catalog.write_bytes(original)
    c = remove(7)
    assert local_data(root, b, "main.a")[1][0]["data_file"] == local_data(root, c, "main.a")[1][0]["data_file"]
    shutil.move(str(root / "tables"), str(root / "offline"))

    same_count = fdl(root, ["diff", b, c])
    assert "main.a: data changed, still 8 rows" in same_count, same_count
    diff_out = fdl(root, ["diff", a, b])
    assert "data changed, 9 to 8 rows" in diff_out, diff_out

    puf = root / ".fdl/commits" / b / "catalog/main.a/data/deletes.puffin"
    raw = bytearray(puf.read_bytes())
    raw[12] ^= 1
    puf.write_bytes(bytes(raw))
    out = run(root, ["diff", a, b])
    assert out.returncode != 0 and "checksum" in out.stderr, out.stderr


# ===========================================================================
# Tests from legacy.rs (66..72)
# ===========================================================================


def _continue_release(tmp_path: Path, version: str) -> None:
    root = tmp_path / "shop"
    site = tmp_path / "site"
    copy_tree(LEGACY_FIXTURES / "common", site)
    copy_tree(LEGACY_FIXTURES / version, site)
    release = read_json(site / "releases/1.0.0.json")
    old = release["fdl:commit"]
    old_path = site / release["path"]
    descriptor = read_json(old_path)
    ds_id = descriptor.get("id") or descriptor["fdl:id"]
    root.mkdir(parents=True, exist_ok=True)
    # The bytes of the published guide, without Windows line ends.
    (root / "README.md").write_bytes(b"# shop\n")
    source = root / "datapackage.json"
    doc: dict[str, Any] = {
        "$schema": "https://fdl.queria.io/schemas/v2/dataset.json",
        "name": "shop",
        "id": ds_id,
        "resources": [],
        "fdl:publish": {"h": {"url": "https://example.com/shop/", "store": "../site"}},
        "fdl:ducklake": {"catalog": "metadata.db", "path": "tables/"},
    }
    write_json(source, doc)

    fdl(root, ["ducklake", "fetch", "--pushed"])
    assert fdl(root, ["commit", "--to", "h"]).strip() == "nothing to commit"

    parent = root / ".fdl/commits" / old
    parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(old_path, parent / "datapackage.json")
    (root / ".fdl/HEAD").write_text(f"{old}\n", encoding="utf-8")
    assert fdl(root, ["commit"]).strip() == "nothing to commit"

    doc["title"] = "Updated shop"
    write_json(source, doc)
    nxt = fdl(root, ["commit", "--to", "h"]).strip()
    expected = "minor  dataset: title changed"
    assert fdl(root, ["diff", old, nxt]).strip() == expected
    assert "as 1.1.0" in fdl(root, ["publish"])
    assert fdl(root, ["diff", "1.0.0", "1.1.0"]).strip() == expected

    restored = fdl(root, ["restore", "1.0.0", "-m", "Back"]).strip()
    assert "as 1.2.0" in fdl(root, ["publish"])
    assert fdl(root, ["diff", "1.0.0", "1.2.0"]).strip() == "no difference"
    if version == "alpha.8":
        index = site / "datapackage.json"
        vlist = read_json(index)
        vlist.pop("id", None)
        write_json(index, vlist)
        fdl(root, ["expire", "1.0.0"])
    fdl(root, ["expire", "1.0.0", "--yes"])
    assert not old_path.exists()
    for tbl in ["main.plain", "main.trimmed"]:
        res = resource(descriptor, tbl)
        fobj = res["fdl:files"][0]
        objs = [fobj] + ([fobj["deletes"]] if "deletes" in fobj else [])
        for obj in objs:
            raw = (site / obj["path"]).read_bytes()
            assert obj["hash"] == f"sha256:{sha256_hex(raw)}"
        cat_dir = site / f"catalog/{restored}/{tbl}"
        assert (cat_dir / "metadata/data.avro").is_file()
        assert (cat_dir / "data/deletes.puffin").is_file() == (tbl == "main.trimmed")
    assert fdl(root, ["diff", "1.2.0", "1.1.0"]).strip() == expected


def test_66_legacy_alpha_8(tmp_path: Path) -> None:
    _continue_release(tmp_path, "alpha.8")


def test_67_legacy_rc_1(tmp_path: Path) -> None:
    _continue_release(tmp_path, "rc.1")


def test_68_legacy_rc_2(tmp_path: Path) -> None:
    _continue_release(tmp_path, "rc.2")


def test_69_push_and_publish_again_with_legacy_catalogs(tmp_path: Path) -> None:
    for version in ["alpha.8", "rc.1", "rc.2"]:
        sub = tmp_path / version.replace(".", "_")
        sub.mkdir()
        root = sub / "shop"
        site = sub / "site"
        copy_tree(LEGACY_FIXTURES / "common", site)
        copy_tree(LEGACY_FIXTURES / version, site)
        copy_tree(LEGACY_FIXTURES / "published" / version, site)
        index = site / "datapackage.json"
        vlist = read_json(index)
        entry = vlist["resources"][0]
        cid = entry["fdl:commit"]
        mpath = site / entry["path"]
        raw_bytes = mpath.read_bytes()
        descriptor = read_json(mpath)
        parent = root / ".fdl/commits" / cid
        parent.mkdir(parents=True, exist_ok=True)
        (parent / "datapackage.json").write_bytes(raw_bytes)
        (root / ".fdl/HEAD").write_text(f"{cid}\n", encoding="utf-8")
        write_json(
            root / "datapackage.json",
            {
                "name": "shop",
                "id": descriptor.get("id") or descriptor["fdl:id"],
                "resources": [],
                "fdl:publish": {"h": {"url": "https://example.com/shop/", "store": "../site"}},
            },
        )
        fdl(root, ["push", cid, "--to", "h"])
        assert "as 1.0.0" in fdl(root, ["publish", cid, "--to", "h"])
        assert read_json(index) == vlist
        assert mpath.read_bytes() == raw_bytes
        if version == "alpha.8":
            assert not (site / f"datapackage-{cid}.json").exists()
            assert "id" not in vlist
            out = run(root, ["expire", "1.0.0", "--yes"])
            assert out.returncode != 0
            assert "is the latest" in out.stderr
            mpath.write_bytes(raw_bytes + b" ")
            out = run(root, ["expire", "1.0.0", "--yes"])
            assert out.returncode != 0
            assert "SHA-256 mismatch" in out.stderr
            assert read_json(index) == vlist


def test_70_legacy_alpha_manifest_normalizes_cleanly_for_commit_restore_parts_and_export(tmp_path: Path) -> None:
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
    ds_id = src["id"]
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
    src["contributors"] = [{"id": "alice", "title": "Alice", "url": "https://example.org/alice", "roles": ["author"]}]
    src["entities"] = [
        {
            "name": "acme.sale",
            "title": {"en": "Sale", "ja": "売上"},
            "former_names": ["acme.order"],
            "register": {"table": "main.sales", "column": "id"},
        }
    ]
    (root / "datapackage.json").write_text(json.dumps(src, indent=2), encoding="utf-8")
    (root / "sales.fdl.yml").write_text(
        "table: main.sales\ntitle:\n  en: Sales\n  ja: 売上\nprimary_key: [id]\nkeywords: [orders]\n"
        "columns:\n  - name: id\n    entity: acme.sale\n    description: Sale ID\n"
        "  - name: flag\n    dimension: categorical\n  - name: amount\n    granularity: year\n",
        encoding="utf-8",
    )

    c1 = fdl(root, ["commit", "-m", "v1"]).strip()
    fdl(root, ["publish"])
    v2_m = read_json(site / f"datapackage-{c1}.json")
    table_v2 = resource(v2_m, "main.sales")
    readme_v2 = resource(v2_m, "README.md")
    rel_path = first_key(site, c1, "main.sales")
    raw_bytes = (root / rel_path).read_bytes()
    legacy_file = {
        "path": rel_path,
        "bytes": len(raw_bytes),
        "rows": 1,
        "hash": f"sha256:{sha256_hex(raw_bytes)}",
        "lower": {"1": "1", "2": "1"},
        "upper": {"1": "1", "2": "1"},
    }
    legacy_manifest = {
        "$schema": "https://fdl.queria.io/profiles/2/datapackage.json",
        "name": "legacy_shop",
        "fdl:id": ds_id,
        "fdl:commit": c1,
        "created": v2_m["created"],
        "fdl:author": v2_m["fdl:author"],
        "fdl:ducklakeCatalog": v2_m["fdl:ducklakeCatalog"],
        "fdl:message": "v1",
        "language": "en",
        "title": {"en": "Legacy Shop", "ja": "旧ショップ"},
        "description": {"en": "Sales records"},
        "topics": {"en": ["retail"], "ja": ["小売"]},
        "synonyms": {"en": ["store"]},
        "licenses": src["licenses"],
        "sources": src["sources"],
        "contributors": src["contributors"],
        "entities": src["entities"],
        "resources": [
            {
                "name": "sales",
                "format": "parquet",
                "mediatype": "application/vnd.apache.parquet",
                "title": {"en": "Sales", "ja": "売上"},
                "topics": {"en": ["orders"]},
                "primary_key": ["id"],
                "fdl:lastColumnId": table_v2["fdl:lastColumnId"],
                "fdl:profile": table_v2["fdl:profile"],
                "fdl:unchecked": [],
                "schema": {
                    "fields": [
                        {"name": "id", "type": "integer", "fdl:id": 1, "fdl:type": "long", "entity": "acme.sale", "description": {"en": "Sale ID"}},
                        {"name": "flag", "type": "boolean", "fdl:id": 2, "fdl:type": "boolean", "dimension": "categorical"},
                        {"name": "amount", "type": "integer", "fdl:id": 3, "fdl:type": "long", "granularity": "year"},
                    ]
                },
                "fdl:files": [legacy_file],
            },
            readme_v2,
        ],
    }
    (site / "commits").mkdir(parents=True, exist_ok=True)
    legacy_bytes = json.dumps(legacy_manifest, indent=2).encode("utf-8")
    legacy_hash = f"sha256:{sha256_hex(legacy_bytes)}"
    (site / f"datapackage-{c1}.json").unlink()
    (site / f"commits/{c1}.json").write_bytes(legacy_bytes)
    cat = read_json(site / "datapackage.json")
    cat["resources"][0]["path"] = f"commits/{c1}.json"
    cat["resources"][0]["hash"] = legacy_hash
    (site / "datapackage.json").write_text(json.dumps(cat, indent=2), encoding="utf-8")
    (site / "releases/1.0.0.json").write_text(json.dumps(cat["resources"][0], indent=2), encoding="utf-8")
    shutil.rmtree(root / ".fdl")

    exported_text = fdl(base, ["export", "--from", site_url])
    exported = json.loads(exported_text)
    schema_doc = read_json(V2_MANIFEST_SCHEMA)
    validator = jsonschema.Draft202012Validator(schema_doc)
    errs = [e.message for e in validator.iter_errors(exported)]
    assert not errs, f"normalized legacy manifest failed v2/manifest.json: {errs}"

    fdl(root, ["ducklake", "fetch"])
    assert fdl(root, ["commit", "--to", "default"]).strip() == "nothing to commit"

    csv.write_text("id,flag,amount\n1,true,100\n2,false,200\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    c2 = fdl(root, ["commit", "--to", "default", "-m", "add row"]).strip()
    assert c2 != "nothing to commit"
    pub2 = fdl(root, ["publish"])
    assert "as 1.0.1" in pub2, pub2

    assert fdl(root, ["restore", "1.0.0", "-m", "Restore legacy 1.0.0"]).strip()
    assert fdl(root, ["restore", "1.0.0", "--data-only", "-m", "Restore legacy data"]).strip()

    (site / "datapackage.json").write_text(json.dumps(cat, indent=2), encoding="utf-8")
    (site / "releases/1.0.1.json").unlink()
    fdl(root, ["table", "add", str(csv)])
    assert fdl(root, ["commit", "--to", "default", "--data-only", "-m", "data"]).strip() != "nothing to commit"
    src["title"] = {"en": "Renamed Shop", "ja": "新ショップ"}
    (root / "datapackage.json").write_text(json.dumps(src, indent=2), encoding="utf-8")
    assert fdl(root, ["commit", "--to", "default", "--meta-only", "-m", "meta"]).strip() != "nothing to commit"


def test_71_repackage_uses_only_the_latest_legacy_release(tmp_path: Path) -> None:
    root = tmp_path / "shop"
    site = tmp_path / "site"
    copy_tree(LEGACY_FIXTURES / "common", site)
    copy_tree(LEGACY_FIXTURES / "alpha.8", site)
    vlist_bytes = (site / "datapackage.json").read_bytes()
    release = read_json(site / "releases/1.0.0.json")
    old = release["fdl:commit"]
    mpath = site / release["path"]
    original = mpath.read_bytes()
    descriptor = read_json(mpath)
    source = root / "datapackage.json"
    root.mkdir(parents=True, exist_ok=True)
    doc: dict[str, Any] = {
        "name": "shop",
        "id": str(now_v7()),
        "resources": [],
        "title": "Uncommitted",
        "fdl:publish": {"h": {"url": "https://example.com/shop/", "store": "../site"}},
    }
    write_json(source, doc)
    args = ["repackage", "--to", "h", "-m", "Upgrade descriptor"]

    def failed(a: list[str]) -> str:
        out = run(root, a)
        assert out.returncode != 0
        return out.stderr

    assert "another dataset id" in failed(args)
    assert not (root / ".fdl/HEAD").exists()
    doc["id"] = descriptor["fdl:id"]
    write_json(source, doc)

    deletes = descriptor["resources"][1]["fdl:files"][0]["deletes"]
    collision = root / deletes["path"]
    collision.parent.mkdir(parents=True, exist_ok=True)
    collision.write_text("not Parquet", encoding="utf-8")
    first = fdl(root, args).strip()
    nxt = fdl(root, args).strip()
    assert first != nxt
    collision.unlink()
    assert (site / "datapackage.json").read_bytes() == vlist_bytes
    assert not (site / f"datapackage-{nxt}.json").exists()
    assert read_json(source) == doc

    commit_dir = root / ".fdl/commits" / nxt
    package = read_json(commit_dir / "datapackage.json")
    assert package["fdl:base"] == old
    assert package["fdl:message"] == "Upgrade descriptor"
    assert package["fdl:ducklakeCatalog"] == descriptor["fdl:ducklakeCatalog"]
    assert "fdl:gitHead" not in package
    assert "title" not in package
    assert (commit_dir / "catalog/main.trimmed/data/deletes.puffin").is_file()
    assert (commit_dir / "catalog/main.plain/metadata/data.avro").is_file()
    assert fdl(root, ["diff", "1.0.0", nxt]).strip() == "no difference"
    fdl(root, ["push", "--to", "h", nxt])
    assert "as 1.0.1" in fdl(root, ["publish", "--to", "h", nxt])
    assert fdl(root, ["diff", "1.0.0", "1.0.1"]).strip() == "no difference"
    assert fdl(root, args).strip() == "nothing to repackage"
    assert (root / ".fdl/HEAD").read_text(encoding="utf-8").strip() == nxt
    assert mpath.read_bytes() == original
    fdl(root, ["push", "--to", "h", first])
    assert "was not made from version" in failed(["publish", "--to", "h", first])


def test_72_repackage_skips_current_descriptors_with_legacy_inventories(tmp_path: Path) -> None:
    for version in ["rc.1", "rc.2"]:
        sub = tmp_path / version.replace(".", "_")
        sub.mkdir()
        root = sub / "shop"
        site = sub / "site"
        copy_tree(LEGACY_FIXTURES / version, site)
        release = read_json(site / "releases/1.0.0.json")
        descriptor = read_json(site / release["path"])
        root.mkdir(parents=True, exist_ok=True)
        write_json(
            root / "datapackage.json",
            {
                "name": "shop",
                "id": descriptor["id"],
                "resources": [],
                "fdl:publish": {"h": {"url": "https://example.com/shop/", "store": "../site"}},
            },
        )
        assert fdl(root, ["repackage", "--to", "h", "-m", "Upgrade"]).strip() == "nothing to repackage"
        assert not (root / ".fdl/HEAD").exists()


# ---------------------------------------------------------------------------
# 73-74. A build that restores only the published descriptor
# ---------------------------------------------------------------------------


def test_73_restored_descriptor_recovers_only_its_published_catalog(tmp_path: Path) -> None:
    root = project(tmp_path)
    first = fdl(root, ["commit"]).strip()
    fdl(root, ["publish", first])
    commit_dir = root / ".fdl" / "commits" / first
    catalog = commit_dir / "catalog"
    source = commit_dir / "datapackage.json"
    published = tmp_path / "site" / f"datapackage-{first}.json"
    catalog_only(tmp_path / "site", first)
    original = published.read_bytes()
    source.write_bytes(original)

    for args in (["commit", "--to", "h"], ["push", first], ["publish", first]):
        shutil.rmtree(catalog)
        out = fdl(root, args)
        if args[0] == "commit":
            assert out.strip() == "nothing to commit"
        assert source.read_bytes() == original
        assert published.read_bytes() == original
        assert len(local_data(root, first, "main.t")[1]) == 1
        assert fdl(root, ["commit"]).strip() == "nothing to commit"

    # Restore an earlier commit after publishing a different set of rows.
    csv = tmp_path / "t.csv"
    csv.write_text("a\n1\n2\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    latest = fdl(root, ["commit"]).strip()
    fdl(root, ["publish", latest])
    shutil.rmtree(catalog)
    fdl(root, ["push", first])
    assert local_data(root, first, "main.t")[1][0]["data_file"]["record_count"] == 1
    assert (root / ".fdl" / "HEAD").read_text().strip() == latest
    assert sorted(p.name for p in (root / ".fdl" / "commits").iterdir()) == sorted([first, latest, first + ".db", latest + ".db"])


def test_74_recovery_rejects_unverified_descriptors_and_partial_catalogs(tmp_path: Path) -> None:
    root = project(tmp_path)
    commit_id = fdl(root, ["commit"]).strip()
    fdl(root, ["publish", commit_id])
    commit_dir = root / ".fdl" / "commits" / commit_id
    catalog = commit_dir / "catalog"
    source = commit_dir / "datapackage.json"
    original = source.read_bytes()

    data = catalog / "main.t" / "metadata" / "data.avro"
    data.unlink()
    assert run(root, ["commit", "--to", "h"]).returncode != 0
    assert not data.exists()

    shutil.rmtree(catalog)
    assert run(root, ["commit"]).returncode != 0

    source.write_bytes(original + b" ")
    failed = run(root, ["commit", "--to", "h"])
    assert failed.returncode != 0
    assert "SHA-256 mismatch" in failed.stderr
    assert not catalog.exists()

    source.write_bytes(original)
    (tmp_path / "site" / "catalog" / commit_id / "main.t" / "metadata" / "data.avro").unlink()
    assert run(root, ["commit", "--to", "h"]).returncode != 0
    assert not catalog.exists()
    assert source.read_bytes() == original


def test_republish_catalog_only_with_original_local_catalog(tmp_path: Path) -> None:
    root = project(tmp_path)
    commit = fdl(root, ["commit"]).strip()
    fdl(root, ["publish", commit])
    site = tmp_path / "site"
    published = site / f"datapackage-{commit}.json"
    original = published.read_bytes()
    local = root / ".fdl" / "commits" / commit / "datapackage.json"
    assert "fdl:files" in read_json(published)["resources"][0]
    catalog_only(site, commit, local_manifest=local)
    expected = local.read_bytes()
    listing = (site / "datapackage.json").read_bytes()
    for command in ("push", "publish"):
        fdl(root, [command, commit])
        assert published.read_bytes() == expected
        assert (site / "datapackage.json").read_bytes() == listing
        for changed in (expected + b" ", original + b" "):
            published.write_bytes(changed)
            result = run(root, [command, commit])
            assert result.returncode != 0
            assert "differs from the local commit" in result.stderr
            assert published.read_bytes() == changed
        published.write_bytes(expected)
