"""Writer-side diffs for views and macros, without public SQL descriptors."""

from pathlib import Path
import json
import os
import subprocess
import sys

import fdl
from fdl.project import Project, init_project


def run(root: Path, *args: str, ok: bool = True) -> str:
    result = subprocess.run(
        [str(Path(sys.executable).with_name("fdl")), *args], cwd=root, capture_output=True,
        env=dict(os.environ, FDL_AUTHOR_NAME="Tester"), encoding="utf-8", timeout=60,
    )
    assert (result.returncode == 0) == ok, result.stderr
    return result.stdout.strip() if ok else result.stderr


def test_catalog_only_changes_are_versioned(tmp_path: Path) -> None:
    root, site = tmp_path / "work", tmp_path / "site"
    init_project(root, "shop")
    site.mkdir()
    run(root, "host", "add", str(site))
    with fdl.connect(root) as db:
        db.execute("CREATE TABLE sales AS SELECT 42 AS price")
        db.execute("CREATE VIEW total AS SELECT sum(price) AS amount FROM sales")
        db.execute("CREATE MACRO scale(x, n:=2) AS x*n")
    first = run(root, "commit", "-m", "first")
    run(root, "publish", first)
    with fdl.connect(root) as db:
        db.execute("CREATE OR REPLACE VIEW total AS SELECT sum(price)+1 AS amount FROM sales")
    assert "main.total: view changed" in run(root, "status")
    second = run(root, "commit", "-m", "view only")
    assert "main.total: view changed" in run(root, "diff", first, second)
    run(root, "publish", second)
    assert "main.total: view changed" in run(root, "diff", "1.0.0", "1.0.1")

    with fdl.connect(root) as db:
        db.execute("CREATE OR REPLACE MACRO scale(x, n:=3) AS x*n")
    assert "main.scale: macro changed" in run(root, "status")
    assert "1.0.2" in run(root, "publish", "-m", "default only")
    assert "main.scale: macro changed" in run(root, "diff", "1.0.1", "1.0.2")
    assert "nothing to commit" in run(root, "commit")
    with fdl.connect(root) as db:
        db.execute("DROP VIEW total")
        db.execute("CREATE MACRO rows_of_shop() AS TABLE FROM sales")
    status = run(root, "status")
    assert "main.total: view removed" in status
    assert "main.rows_of_shop: macro added" in status
    assert "uncommitted" in run(root, "restore", "1.0.0", "-m", "rollback", ok=False)
    run(root, "publish", "-m", "table macro")
    run(root, "restore", "1.0.0", "-m", "rollback")
    with fdl.connect(root) as db:
        assert db.execute("SELECT scale(amount) FROM total").fetchone() == (84,)
    assert "nothing to commit" in run(root, "status")
    for path in site.glob("datapackage-*.json"):
        assert "scale" not in json.dumps(json.loads(path.read_bytes()))


def test_missing_or_damaged_catalog_does_not_hide_changes(tmp_path: Path) -> None:
    init_project(tmp_path, "shop")
    with fdl.connect(tmp_path) as db:
        db.execute("CREATE TABLE sales AS SELECT 42 AS price")
    first = run(tmp_path, "commit", "-m", "first")
    with fdl.connect(tmp_path) as db:
        db.execute("CREATE VIEW total AS SELECT sum(price) FROM sales")
    old = tmp_path / ".fdl" / "commits" / f"{first}.db"
    old.write_bytes(old.read_bytes() + b"extra")
    assert "SHA-256 mismatch" in run(tmp_path, "commit", ok=False)
    old.unlink()
    assert "cannot compare DuckLake definitions" in run(tmp_path, "status")
    assert "cannot compare DuckLake definitions" in run(tmp_path, "commit", ok=False)
    assert Project(tmp_path).head() == first


def test_dual_catalog_lifecycle(tmp_path: Path) -> None:
    import duckdb
    from fdl.sql import sql_string

    root, site = tmp_path / "work", tmp_path / "site"
    init_project(root, "shop")
    run(root, "host", "add", str(site), "--url", "https://example.org/ds/")
    with fdl.connect(root) as db:
        db.execute("CREATE TABLE sales AS SELECT i FROM range(5) t(i)")
        db.execute("CREATE TABLE empty_rows (id integer)")
        db.execute("COMMENT ON TABLE sales IS 'writer-only-comment'")
        db.execute("CREATE VIEW totals AS SELECT sum(i) AS amount FROM sales")
        db.execute("CREATE MACRO twice(x) AS x*2")
        db.execute("CREATE MACRO rows_of(tab) AS TABLE FROM query_table(tab)")

    def publish(message: str | None = None) -> Path:
        out = run(root, "publish", "--ducklake", *(["-m", message] if message else []))
        cid = (root / ".fdl/HEAD").read_text().strip()
        assert cid in out
        path = site / "catalog" / cid / "metadata.db"
        data = path.read_bytes()
        assert b"writer-only-comment" not in data
        assert str(root).encode() not in data
        with duckdb.connect(str(path), read_only=True) as conn:
            assert conn.execute("SELECT value FROM ducklake_metadata WHERE key='data_path'").fetchall() == [
                ("https://example.org/ds/tables/",)
            ]
            assert conn.execute("SELECT count(*) FROM ducklake_snapshot").fetchone() == (1,)
        return path

    def attach(db, name: str, path: Path) -> None:
        db.execute(
            f"ATTACH {sql_string('ducklake:' + str(path))} AS {name} "
            f"(READ_ONLY, DATA_PATH {sql_string((site / 'tables').as_posix() + '/')}, OVERRIDE_DATA_PATH true)"
        )

    first = publish("first")
    before = set(site.rglob("*.parquet"))
    with fdl.connect(root) as db:
        db.execute("DELETE FROM sales WHERE i=1")
        db.execute("CREATE OR REPLACE MACRO twice(x) AS x*3")
    second = publish("delete")
    with duckdb.connect() as db:
        attach(db, "original", first)
        attach(db, "changed", second)
        for name, count, value in [("original", 5, 20), ("changed", 4, 27)]:
            assert db.execute(f"SELECT {name}.main.twice(amount) FROM {name}.main.totals").fetchone() == (value,)
            assert db.execute(f"SELECT count(*) FROM {name}.main.rows_of('{name}.main.sales')").fetchone() == (count,)
    run(root, "restore", "1.0.0", "-m", "return")
    restored = publish()
    run(root, "host", "expire", "1.0.0", "1.0.1", "--yes")
    assert not first.exists() and not second.exists()
    assert before == set(site.rglob("*.parquet"))
    with duckdb.connect() as db:
        attach(db, "restored", restored)
        assert db.execute("SELECT restored.main.twice(amount) FROM restored.main.totals").fetchone() == (20,)


def test_iceberg_only_is_default_and_immutable(tmp_path: Path) -> None:
    root, site = tmp_path / "work", tmp_path / "site"
    init_project(root, "shop")
    run(root, "host", "add", str(site))
    with fdl.connect(root) as db:
        db.execute("CREATE TABLE sales AS SELECT 42 AS price")
    cid = run(root, "commit", "-m", "first")
    run(root, "push", cid)
    assert "already pushed" in run(root, "publish", "--ducklake", cid, ok=False)
    assert not (site / "catalog" / cid / "metadata.db").exists()
    assert not (site / "datapackage.json").exists()


def test_dual_retry_checks_frozen_definitions(tmp_path: Path) -> None:
    import duckdb

    root, site = tmp_path / "work", tmp_path / "site"
    init_project(root, "shop")
    run(root, "host", "add", str(site))
    with fdl.connect(root) as db:
        db.execute("CREATE TABLE sales AS SELECT 1 AS id")
        db.execute("CREATE VIEW latest_sales AS FROM sales")
    cid = run(root, "commit", "-m", "first")
    run(root, "push", "--ducklake", cid)
    path = site / "catalog" / cid / "metadata.db"
    good = path.read_bytes()
    with duckdb.connect(str(path)) as db:
        db.execute("UPDATE ducklake_view SET sql='SELECT 0 AS id'")
    assert "differs in ducklake_view" in run(root, "publish", "--ducklake", cid, ok=False)
    assert not (site / "datapackage.json").exists()
    path.write_bytes(good)
    run(root, "publish", "--ducklake", cid)
    assert path.read_bytes() == good


def test_dual_retry_rejects_legacy_catalog_without_replacing_it(tmp_path: Path) -> None:
    import duckdb

    root, site = tmp_path / "work", tmp_path / "site"
    init_project(root, "shop")
    run(root, "host", "add", str(site))
    with fdl.connect(root) as db:
        db.execute("CREATE TABLE sales AS SELECT 1 AS id")
    cid = run(root, "commit", "-m", "first")
    run(root, "push", "--ducklake", cid)
    path = site / "catalog" / cid / "metadata.db"
    # Simulate the pre-release state after a 0.60.0 push. Even a catalog
    # declaring 1.0 could use 2.0 storage and the 1.1 seed schema.
    from fdl.sql import sql_path

    good = path.read_bytes()
    legacy = tmp_path / "legacy.db"
    with duckdb.connect() as db:
        db.execute(f"ATTACH {sql_path(path)} AS original (READ_ONLY)")
        db.execute(f"ATTACH {sql_path(legacy)} AS olddb (BLOCK_SIZE 16384)")
        db.execute("COPY FROM DATABASE original TO olddb")
    for with_tag in (False, True):
        if with_tag:
            legacy.write_bytes(good)  # Isolate the layout mismatch from the storage mismatch.
            with duckdb.connect(str(legacy)) as db:
                db.execute("CREATE TABLE ducklake_view_column_tag (view_id BIGINT)")
        before = legacy.read_bytes()
        path.write_bytes(before)
        assert "retry with the original CLI" in run(root, "publish", "--ducklake", cid, ok=False)
        assert path.read_bytes() == before
        assert not (site / "datapackage.json").exists()


def test_dual_refuses_nested_schemas(tmp_path: Path) -> None:
    import duckdb
    import pytest
    from fdl import manifest, reader_catalog
    from fdl.errors import FdlError
    from fdl.sql import sql_string

    src = tmp_path / "src.db"
    with duckdb.connect() as db:
        db.execute(f"ATTACH {sql_string('ducklake:' + str(src))} AS lake (DUCKLAKE_VERSION '1.1')")
        db.execute("CREATE SCHEMA lake.child")
    with duckdb.connect(str(src)) as db:
        db.execute("UPDATE ducklake_metadata SET value='tables/' WHERE key='data_path'")
        db.execute("UPDATE ducklake_schema SET parent_schema_id=0 WHERE schema_name='child'")
    with pytest.raises(FdlError, match="nested schemas"):
        reader_catalog._build(src, tmp_path / "metadata.db", "https://example.org/", manifest.Snapshot({}))
