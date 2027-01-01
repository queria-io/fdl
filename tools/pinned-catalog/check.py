"""Exercise a local static catalog through two independent REST readers."""
import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import sys
from threading import Thread
from urllib.error import HTTPError
from urllib.request import urlopen

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
from static_host import create_server
from fdl.host import Host
from fdl.store import LocalStore


def read(url, version):
    with duckdb.connect() as db:
        db.execute("LOAD httpfs; LOAD iceberg")
        db.execute(
            f"ATTACH 'x' AS pinned (TYPE iceberg, ENDPOINT '{url}', "
            "AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none')"
        )
        if version == "missing":
            assert db.execute("SELECT n FROM pinned.main.ordinary").fetchall() == [(1,)]
            try:
                db.execute("SELECT * FROM pinned.main.filtered").fetchall()
            except duckdb.Error as error:
                if str(error) and not any(s in str(error).lower() for s in ("404", "not found", "does not exist")):
                    raise
            else:
                raise AssertionError("Read a table with missing REST metadata")
        else:
            for table, values in {
                "ordinary": [version], "blank": [], "filtered": [1, 3] if version == 1 else [1]
            }.items():
                rows = db.execute(f"SELECT * FROM pinned.main.{table} ORDER BY n")
                assert [(d[0], str(d[1])) for d in rows.description] == [("n", "INTEGER")]
                assert rows.fetchall() == [(v,) for v in values], table
    print("DuckDB OK", version, flush=True)
    subprocess.run(["node", Path(__file__).with_name("read.mjs"), url, str(version)],
                   check=True, timeout=60)


def check(root, binary, previous):
    work, site = root / "project", root / "site"
    work.mkdir()
    site.mkdir()
    env = dict(os.environ, FDL_AUTHOR_NAME="Test")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host = f"http://127.0.0.1:{sock.getsockname()[1]}/"

    writer = previous or binary

    def cli(*args):
        return subprocess.check_output([writer, *args], cwd=work, env=env, text=True,
                                       timeout=90).strip()

    print(cli("--version"), "DuckDB", duckdb.__version__, flush=True)
    cli("init", "--name", "sample")
    cli("host", "add", site, "--url", host)
    source = work / "datapackage.json"
    doc = json.loads(source.read_text())
    if previous:
        doc["fdl:ducklake"] = {"catalog": "metadata.db", "path": "tables/"}
    else:
        cli("config", "ducklake", "metadata.db")
    doc["licenses"] = ["CC0-1.0"]
    source.write_text(json.dumps(doc))

    def publish(number, sql):
        with duckdb.connect() as db:
            db.execute("LOAD ducklake")
            db.execute(f"ATTACH 'ducklake:{work}/metadata.db' AS lake "
                       f"(DATA_PATH '{work}/tables/', DATA_INLINING_ROW_LIMIT 0)")
            for statement in sql:
                db.execute(statement)
            db.execute("DETACH lake")
        commit = cli("commit", "-m", f"sample {number}")
        local = work / ".fdl" / "commits" / commit
        package = (local / "datapackage.json").read_bytes()
        tables = [r for r in json.loads(package)["resources"] if r.get("type") == "table"]
        assert len(tables) == 3
        for table in tables:
            assert "path" not in table
            location = local / "catalog" / table["name"] / "metadata/v1.metadata.json"
            with duckdb.connect() as db:
                db.execute("LOAD iceberg")
                values = db.execute("SELECT n FROM iceberg_scan(?) ORDER BY n", [str(location)])
                expected = {"main.blank": [], "main.ordinary": [(number,)],
                            "main.filtered": [(1,), (3,)] if number == 1 else [(1,)]}
                assert values.fetchall() == expected[table["name"]], table["name"]
        assert all("fdl:files" not in table for table in tables)
        cli("publish", commit)
        published = (site / f"datapackage-{commit}.json").read_bytes()
        if number == 1 and previous:
            old = [r for r in json.loads(published)["resources"] if r.get("type") == "table"]
            assert len(old) == 3 and all("fdl:files" in r for r in old)
        else:
            assert published == package
        assert list((site / "catalog" / commit / "main.filtered").rglob("*.puffin"))
        return commit

    first = publish(1, [
        "CREATE TABLE lake.main.ordinary AS SELECT 1 AS n",
        "CREATE TABLE lake.main.blank(n INTEGER)",
        "CREATE TABLE lake.main.filtered AS SELECT * FROM (VALUES (1),(2),(3)) t(n)",
        "DELETE FROM lake.main.filtered WHERE n = 2",
    ])

    original = site / f"datapackage-{first}.json"
    before = original.read_bytes()
    if previous:
        writer = binary
        settings = json.loads(source.read_text())
        for key in ("fdl:ducklake", "fdl:publish", "fdl:dbt"):
            settings.pop(key, None)
        if "fdl:id" in settings:
            settings["id"] = settings.pop("fdl:id")
        source.write_text(json.dumps(settings))
        cli("config", "ducklake", "metadata.db")
        cli("host", "add", site, "--url", host)
        print("Continuing with", cli("--version"), flush=True)
        cli("push", first)
        cli("publish", first)
        assert original.read_bytes() == before

    # A fresh build can start with HEAD and only the published descriptor.
    restored = work / ".fdl" / "commits" / first
    shutil.rmtree(restored / "catalog")
    (restored / "datapackage.json").write_bytes(before)
    assert cli("commit", "--to", "default") == "nothing to commit"
    assert (restored / "catalog").is_dir() == (previous is None)
    cli("push", first)
    cli("publish", first)
    assert original.read_bytes() == before
    assert (restored / "datapackage.json").read_bytes() == before

    def resolve(commit):
        resolved = json.loads(cli("url", "--from", host))
        assert resolved["commit"] == commit
        assert resolved["manifest"] == f"{host}datapackage-{commit}.json"
        url = resolved["catalog"]
        assert url == host + "rest/" + commit
        if "FDL_JS" in env:
            actual = subprocess.check_output(
                ["node", "--input-type=module", "-e",
                 "const {resolve} = await import(process.env.FDL_JS);"
                 "const pkg = await resolve(process.argv[1]); console.log(pkg.catalogUrl)",
                 host], text=True, timeout=15,
            ).strip()
            assert actual == url, actual
            return actual
        return url

    server = create_server(Host("test", host, LocalStore(site)))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        pinned = resolve(first)
        read(pinned, 1)
        second = publish(2, [
            "UPDATE lake.main.ordinary SET n = 2",
            "DELETE FROM lake.main.filtered WHERE n = 3",
        ])
        assert first != second
        assert original.read_bytes() == before
        assert json.loads((site / "rest/v1/config").read_text())["overrides"]["prefix"] == second
        updated = resolve(second)
        # Expose only Iceberg objects. Retain the original artifacts outside the server root.
        for child in site.iterdir():
            if child.name not in {"rest", "tables", "catalog"}:
                child.rename(root / child.name)
        read(pinned, 1)
        read(updated, 2)
        entry = site / "rest" / first / "v1/namespaces/main/tables/filtered"
        entry.rename(root / "missing")
        try:
            with urlopen(pinned + "/v1/namespaces/main/tables/filtered", timeout=5):
                raise AssertionError("Expected missing LoadTable response")
        except HTTPError as error:
            assert error.code == 404
        read(pinned, "missing")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def executable(path):
    return Path(shutil.which(path) or path).resolve()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=executable)
    parser.add_argument("--previous-cli", type=executable,
                        help="Publish the first snapshot with the 0.51.0 CLI")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp).resolve(), args.binary, args.previous_cli)
