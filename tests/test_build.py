"""Round trips between the local writer and a fetched DuckLake catalog."""

from contextlib import closing
from pathlib import Path
import shutil
import sqlite3

import duckdb
import pytest

from fdl import build
from fdl.errors import FdlError


def write(path: Path, sql: str) -> int:
    with duckdb.connect() as db:
        db.execute("LOAD ducklake; LOAD sqlite")
        db.execute(build._attach(path, (path.parent / "tables").as_posix() + "/", sqlite=True, version="1.0"))
        db.execute(sql)
        return db.execute("SELECT max(snapshot_id) FROM __ducklake_metadata_lake.ducklake_snapshot").fetchone()[0]


def test_resume_without_copying_old_files(tmp_path: Path) -> None:
    root = tmp_path / "host"
    url = root.as_posix() + "/"
    previous = None
    for i, (sql, count) in enumerate([
        ("CREATE TABLE lake.main.a AS SELECT range AS i FROM range(6)", 6),
        ("INSERT INTO lake.main.a VALUES (6),(7)", 8),
        ("DELETE FROM lake.main.a WHERE i=3", 7),
        ("DELETE FROM lake.main.a WHERE i<6", 2),
    ]):
        workspace = tmp_path / f"stage {i}'s"
        workspace.mkdir()
        work, data = workspace / "work.sqlite", workspace / "tables"
        build.start(work, data=data, published=url, source=previous)
        assert not list(data.rglob("*.parquet"))
        with closing(sqlite3.connect(work)) as conn:
            before = conn.execute("SELECT max(snapshot_id) FROM ducklake_snapshot").fetchone()[0]
        snapshot = write(work, sql)
        assert not build.same_contents(work, before, data=data)
        assert build.same_contents(work, snapshot, data=data)
        frozen = workspace / "metadata.db"
        files = build.freeze(work, frozen, published=url)
        assert list(files) == ["main.a"]
        if i == 2:
            assert len(files["main.a"]) == 3
        shutil.copytree(data, root, dirs_exist_ok=True)
        assert all((root / f).is_file() for f in files["main.a"])
        with duckdb.connect() as db:
            db.execute("LOAD ducklake")
            db.execute(build._attach(frozen, url, sqlite=False, version="1.0", read_only=True))
            assert db.execute("SELECT count(*) FROM lake.main.a").fetchone() == (count,)
        previous = frozen


def test_equality_checks_duplicate_counts_and_types(tmp_path: Path) -> None:
    work, data = tmp_path / "work.sqlite", tmp_path / "tables"
    build.start(work, data=data, published="https://example.org/tables/")
    create = "CREATE OR REPLACE TABLE lake.main.x AS SELECT * FROM (VALUES (1),(1),(2)) t(i)"
    first = write(work, create)
    write(work, create)
    assert build.same_contents(work, first, data=data)
    write(work, create.replace("(1),(1)", "(1),(2)"))
    assert not build.same_contents(work, first, data=data)
    write(work, create.replace("SELECT *", "SELECT i::BIGINT AS i"))
    assert not build.same_contents(work, first, data=data)
    with pytest.raises(FdlError, match="unknown snapshot"):
        build.same_contents(work, 999, data=data)


def test_reject_foreign_path_without_replacing_output(tmp_path: Path) -> None:
    work, data = tmp_path / "work.sqlite", tmp_path / "tables"
    url = "https://example.org/tables/"
    build.start(work, data=data, published=url)
    with pytest.raises(FileExistsError):
        build.start(work, data=data, published=url)
    write(work, "CREATE TABLE lake.main.x AS SELECT 1 AS i")
    target = tmp_path / "metadata.db"
    target.write_bytes(b"previous")
    with closing(sqlite3.connect(work)) as db, db:
        db.execute("UPDATE ducklake_data_file SET path='../outside.parquet'")
    with pytest.raises(FdlError, match="unsafe path"):
        build.freeze(work, target, published=url)
    assert target.read_bytes() == b"previous"
