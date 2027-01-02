"""Exercise the SQL file, Python and existing-connection paths with real releases."""
from pathlib import Path
import sys
from threading import Thread

import duckdb
import pytest

import fdl
from fdl import cli, connection
from fdl.errors import FdlError
from fdl.host import Host
from fdl.store import LocalStore
from static_host import create_server
from test_lifecycle_full import fdl as command, read_json, run, write_json


def test_sql_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "builder's folder"
    command(root, ["init", "--name", "sample"])
    (root / "items.csv").write_text("id\n42\n", encoding="utf-8")
    (root / "load.sql").write_text(
        "CREATE TABLE items AS FROM read_csv('items.csv'); SELECT id FROM items;",
        encoding="utf-8",
    )
    assert "42" in command(root, ["sql", "load.sql"])
    import io
    monkeypatch.setattr(sys, "stdin", io.StringIO("INSERT INTO items VALUES (43);"))
    cli.main(["-C", str(root), "sql", "-"])
    with fdl.connect(root) as db:
        assert db.execute("SELECT sum(id) FROM items").fetchone() == (85,)
    (root / "bad.sql").write_text("SELECT * FROM absent", encoding="utf-8")
    bad = run(root, ["sql", "bad.sql"])
    assert bad.returncode and "absent" in bad.stderr and "Traceback" not in bad.stderr
    command(root, ["commit", "-m", "SQL build"])


@pytest.mark.parametrize("private", [False, True])
def test_verified_inputs(tmp_path: Path, private, monkeypatch) -> None:
    if private:
        monkeypatch.setenv("FDL_DEP_INVENTORY_TOKEN", "test-token")
    site = tmp_path / "site"
    site.mkdir()
    server = create_server(Host("test", "http://127.0.0.1:0/", LocalStore(site)))
    url = f"http://127.0.0.1:{server.server_port}/"
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        root = tmp_path / "consumer"
        command(root, ["init", "--name", "consumer"])
        for name, alias in [("source", "inventory"), ("docs", "definitions"), ("vocabulary", "vocab")]:
            src = tmp_path / name
            command(src, ["init", "--name", name])
            command(src, ["host", "add", str(site / name), "--url", url + name + "/"])
            if name == "source":
                (src / "items.csv").write_text("n\n12\n30\n", encoding="utf-8")
                command(src, ["add", str(src / "items.csv")])
            elif name == "vocabulary":
                (src / "terms.sql").write_text(
                    "CREATE SCHEMA terms; CREATE TABLE terms.entities AS SELECT 42 AS id;",
                    encoding="utf-8",
                )
                command(src, ["sql", "terms.sql"])
            else:
                doc = read_json(src / "datapackage.json")
                doc["resources"] = [{"name": "model", "path": "model.sql"}]
                (src / "model.sql").write_text("SELECT 1", encoding="utf-8")
                write_json(src / "datapackage.json", doc)
            command(src, ["publish", "-m", "test"])
            command(root, ["install", url + name + "/", "--name", alias])
        sql = "SELECT sum(n) FROM inventory.main.items HAVING sum(n) = (SELECT id FROM vocab.terms.entities)"
        with duckdb.connect() as db:
            fdl.attach_inputs(db, root)
            assert db.execute(sql).fetchone() == (42,)
            assert db.execute("SELECT current_database()").fetchone() == ("memory",)
            assert "definitions" not in {r[1] for r in db.execute("PRAGMA database_list").fetchall()}
        (root / "build.sql").write_text("CREATE TABLE result AS " + sql, encoding="utf-8")
        command(root, ["sql", "build.sql"])
        with fdl.connect(root) as db:
            assert db.execute("SELECT * FROM result").fetchone() == (42,)
        path = root / "fdl-lock.json"
        lock = read_json(path)
        lock["dependencies"]["inventory"]["hash"] = "sha256:" + "0" * 64
        write_json(path, lock)
        with pytest.raises(FdlError, match="hash mismatch"):
            fdl.connect(root)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_failed_attach_preserves_callers_catalog(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    command(tmp_path, ["init", "--name", "sample"])
    monkeypatch.setattr(connection, "_inputs", lambda _: {
        "first": "ATTACH ':memory:' AS first", "owned": "ATTACH ':memory:' AS owned",
    })
    with duckdb.connect() as db:
        db.execute("ATTACH ':memory:' AS owned")
        with pytest.raises(duckdb.Error):
            fdl.attach_inputs(db, tmp_path)
        names = {r[1] for r in db.execute("PRAGMA database_list").fetchall()}
        assert "owned" in names and "first" not in names
