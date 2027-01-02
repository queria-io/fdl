"""Managed restore: IDs survive rollback, catalog compaction, and failed commits."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
import subprocess
import sys

import duckdb
import pytest

from fdl import ducklake, fetch, manifest, resume
from fdl.errors import FdlError
from fdl.host import Host
from fdl.project import Project, init_project
from fdl.sql import sql_string
from fdl.store import LocalStore


def _run(root: Path, *args: str) -> str:
    result = subprocess.run(
        [str(Path(sys.executable).with_name("fdl")), *args], cwd=root, capture_output=True,
        env=dict(os.environ, FDL_AUTHOR_NAME="Tester"), encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def _attach(db: duckdb.DuckDBPyConnection, catalog: Path) -> None:
    db.execute(f"ATTACH {sql_string('ducklake:' + str(catalog))} AS lake (DATA_INLINING_ROW_LIMIT 0)")


def _fields(path: Path) -> dict[str, int]:
    with duckdb.connect(str(path), read_only=True) as db:
        return dict(db.execute(
            "SELECT column_name, column_id FROM ducklake_column WHERE end_snapshot IS NULL"
        ).fetchall())


def test_compacted_catalog_preserves_dropped_id(tmp_path: Path) -> None:
    source = tmp_path / "live.db"
    copy = tmp_path / "copy.db"
    with duckdb.connect() as db:
        _attach(db, source)
        db.execute("CREATE TABLE lake.sales (id BIGINT, price BIGINT, private_tax BIGINT)")
        db.execute("ALTER TABLE lake.sales DROP private_tax")
    assert fetch._copy_latest(source, copy, str(tmp_path / "tables") + "/") is None
    with duckdb.connect(str(copy), read_only=True) as db:
        assert not db.execute("SELECT * FROM ducklake_column WHERE column_name = 'private_tax'").fetchall()
    with duckdb.connect() as db:
        _attach(db, copy)
        db.execute("ALTER TABLE lake.sales ADD discount BIGINT")
    assert _fields(copy) == {"id": 1, "price": 2, "discount": 4}


def test_failed_restore_leaves_working_database_intact(tmp_path: Path) -> None:
    init_project(tmp_path, "shop")
    project = Project(tmp_path)
    host = Host("site", "https://example.org/shop/", LocalStore(tmp_path / "site"))
    working = tmp_path / ducklake.MANAGED
    working.parent.mkdir(exist_ok=True)
    with duckdb.connect() as db:
        _attach(db, working)
        db.execute("CREATE TABLE lake.sales (id BIGINT, price BIGINT)")
    _run(tmp_path, "commit", "-m", "initial")
    kept = fetch.keep(project)
    assert kept is not None
    kept["path"] = "commits/a.db"
    raw = (working.parent / "ducklake.db").read_bytes()
    assert host.store.create(kept["path"], raw)
    with duckdb.connect() as db:
        _attach(db, working)
        db.execute("ALTER TABLE lake.sales ADD tax BIGINT")
    latest = manifest.Snapshot({"resources": [{"type": "table", "name": "main.sales", "fdl:lastColumnId": 3}]})
    target = manifest.Snapshot({manifest.KEPT: kept, "resources": [{"type": "table", "name": "main.sales"}]})
    with pytest.raises(FdlError, match="uncommitted DuckLake changes"):
        with resume.restoring(project, host, target, latest):
            pytest.fail("restored despite uncommitted changes")
    _run(tmp_path, "commit", "-m", "tax")
    before = working.read_bytes()
    with pytest.raises(FdlError, match="freeze failed"):
        with resume.restoring(project, host, target, latest):
            assert _fields(working) == {"id": 1, "price": 2}
            raise FdlError("freeze failed")
    assert working.read_bytes() == before
    assert host.store.read(kept["path"]).bytes == raw


@pytest.mark.parametrize("clone", [False, True])
def test_restore_then_edit_and_publish(tmp_path: Path, clone: bool) -> None:
    site = tmp_path / "site"
    root = tmp_path / "work"
    root.mkdir()
    site.mkdir()
    _run(root, "init", "--name", "shop")
    _run(root, "host", "add", str(site), "--url", "https://example.org/shop/")
    csv = root / "sales.csv"
    csv.write_text("id,price\n1,12\n")
    _run(root, "add", csv.name)
    first = _run(root, "commit", "-m", "initial")
    _run(root, "publish", first)
    initial = site / "commits" / f"{first}.db"
    saved = initial.read_bytes()
    data = next((root / "tables").rglob("*.parquet"))
    old_data = data.read_bytes()
    csv.write_text("id,price,tax\n2,99,5\n")
    _run(root, "add", "--replace", csv.name)
    _run(root, "publish", _run(root, "commit", "-m", "tax"))
    data.unlink()  # The previous version is now available only from the host.
    if clone:
        checkout = tmp_path / "checkout"
        checkout.mkdir()
        for name in ["datapackage.json", "README.md"]:
            shutil.copyfile(root / name, checkout / name)
        _run(checkout, "host", "add", str(site), "--url", "https://example.org/shop/")
        data = checkout / data.relative_to(root)
        root = checkout
        csv = root / "sales.csv"
    restored = _run(root, "restore", "1.0.0", "-m", "rollback")
    working = root / ducklake.MANAGED
    with duckdb.connect() as db:
        _attach(db, working)
        assert db.execute("SELECT * FROM lake.sales").fetchall() == [(1, 12)]
    assert initial.read_bytes() == saved
    assert data.read_bytes() == old_data
    assert "nothing to commit" in _run(root, "status")
    meta = root / ".fdl" / "commits" / restored / "catalog/main.sales/metadata/v1.metadata.json"
    assert json.loads(meta.read_text())["last-column-id"] == 3
    _run(root, "publish", restored)
    _run(root, "host", "expire", "1.0.0", "--yes")
    assert (site / "commits" / f"{restored}.db").exists()
    csv.write_text("id,price,discount\n1,12,2\n")
    _run(root, "add", "--replace", csv.name)
    assert _fields(working) == {"id": 1, "price": 2, "discount": 4}
    edited = _run(root, "commit", "-m", "discount")
    _run(root, "publish", edited)
    assert (site / f"datapackage-{edited}.json").is_file()


def test_restore_delete_files_and_edit(tmp_path: Path) -> None:
    root = tmp_path / "work"
    site = tmp_path / "site"
    root.mkdir()
    site.mkdir()
    _run(root, "init", "--name", "shop")
    _run(root, "host", "add", str(site), "--url", "https://example.org/shop/")
    csv = root / "sales.csv"
    csv.write_text("id,price\n1,10\n2,20\n3,30\n")
    _run(root, "add", csv.name)
    with duckdb.connect() as db:
        _attach(db, root / ducklake.MANAGED)
        db.execute("DELETE FROM lake.sales WHERE id = 2")
    _run(root, "publish", _run(root, "commit", "-m", "delete"))
    csv.write_text("id,price\n1,12\n")
    _run(root, "add", "--replace", csv.name)
    _run(root, "publish", _run(root, "commit", "-m", "replace"))
    clone = tmp_path / "clone"
    clone.mkdir()
    for name in ["datapackage.json", "README.md"]:
        shutil.copyfile(root / name, clone / name)
    _run(clone, "host", "add", str(site), "--url", "https://example.org/shop/")
    _run(clone, "restore", "1.0.0", "-m", "restore deletion")
    with duckdb.connect() as db:
        _attach(db, clone / ducklake.MANAGED)
        assert db.execute("FROM lake.sales ORDER BY id").fetchall() == [(1, 10), (3, 30)]
        db.execute("INSERT INTO lake.sales VALUES (4, 40)")
    edited = _run(clone, "commit", "-m", "insert after restore")
    _run(clone, "publish", edited)
    assert (site / f"datapackage-{edited}.json").is_file()


def test_metadata_release_keeps_the_catalog_without_a_public_pointer(tmp_path: Path) -> None:
    site, work = tmp_path / "site", tmp_path / "work"
    work.mkdir()
    _run(work, "init", "--name", "shop")
    _run(work, "host", "add", str(site), "--url", "https://example.org/shop/")
    (work / "sales.csv").write_text("id,price\n1,12\n", encoding="utf-8")
    _run(work, "add", "sales.csv")
    first = _run(work, "commit", "-m", "data")
    _run(work, "publish", first)
    source = work / "datapackage.json"
    source.write_text(json.dumps({**json.loads(source.read_bytes()), "title": "Sales"}))
    second = _run(work, "commit", "--meta-only", "-m", "title")
    _run(work, "publish", second)
    for cid in (first, second):
        data = (site / f"datapackage-{cid}.json").read_bytes()
        assert b"ducklakeCatalog" not in data and b"example.org" not in data
        assert (work / ".fdl/commits" / cid / "datapackage.json").read_bytes() == data
    assert not (site / f"commits/{second}.db").exists()
    record = site / fetch.recovery_key(second)
    entry = json.loads(record.read_bytes())
    assert entry["catalog"]["path"] == f"commits/{first}.db"
    db = site / entry["catalog"]["path"]
    record.write_text(json.dumps({**entry, "catalog": {**entry["catalog"], "path": "commits/../../outside.db"}}))
    rejected = subprocess.run(
        [str(Path(sys.executable).with_name("fdl")), "host", "expire", "1.0.0", "--yes"],
        cwd=work, capture_output=True, encoding="utf-8", timeout=60,
    )
    assert rejected.returncode and "invalid DuckLake recovery path" in rejected.stderr
    assert db.is_file() and (site / fetch.recovery_key(first)).is_file()
    record.write_text(json.dumps(entry))
    _run(work, "host", "expire", "1.0.0", "--yes")
    assert db.is_file() and record.is_file()
    assert not (site / fetch.recovery_key(first)).exists()
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    shutil.copyfile(source, fresh / source.name)
    _run(fresh, "host", "add", str(site), "--url", "https://example.org/shop/")
    _run(fresh, "ducklake", "fetch")
    assert _fields(fresh / ducklake.MANAGED) == {"id": 1, "price": 2}


def test_compacted_catalog_relativizes_same_transaction_table(tmp_path: Path) -> None:
    source = tmp_path / "live.db"
    with duckdb.connect() as db:
        _attach(db, source)
        db.begin()
        db.execute("CREATE SCHEMA lake.fdl")
        db.execute("CREATE TABLE lake.fdl.resources AS SELECT 'guide.pdf' AS name")
        db.commit()
    # DuckLake on Windows can persist an absolute path when the schema
    # and its first table are created together. Reproduce on all systems.
    root = "C:/builder/tables/"
    with duckdb.connect(str(source)) as db:
        db.execute("UPDATE ducklake_metadata SET value = ? WHERE key = 'data_path'", [root])
        db.execute("UPDATE ducklake_schema SET path = 'fdl/', path_is_relative = true WHERE schema_name = 'fdl'")
        db.execute("UPDATE ducklake_data_file SET path = ?, path_is_relative = false", [root + "fdl/resources/a.parquet"])
        db.execute("UPDATE ducklake_table SET path = ?, path_is_relative = false", [root + "fdl/resources/"])
    copy = tmp_path / "copy.db"
    assert fetch._copy_latest(source, copy, "tables/") is None
    with duckdb.connect(str(copy), read_only=True) as db:
        assert db.execute("SELECT path, path_is_relative FROM ducklake_table").fetchone() == ("resources/", True)
        assert db.execute("SELECT path, path_is_relative FROM ducklake_data_file").fetchone() == ("a.parquet", True)
    assert b"C:/builder" not in copy.read_bytes()
    with duckdb.connect(str(source)) as db:
        db.execute("UPDATE ducklake_data_file SET path = 'a.parquet', path_is_relative = true")
        db.execute("UPDATE ducklake_table SET path = 'C:/builder/tables/fdl-other/resources/'")
    assert fetch._copy_latest(source, tmp_path / "outside.db", "tables/") == "1 of its paths are absolute"
