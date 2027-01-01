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


def test_freeze_reuses_identical_parquet_without_changing_workspace(tmp_path: Path) -> None:
    from fdl.disk import sha256_file

    work, data = tmp_path / "work.sqlite", tmp_path / "tables"
    target = tmp_path / "frozen.db"
    host = tmp_path / "published"
    url = host.as_posix() + "/"
    build.start(work, data=data, published=url)
    write(work, "CREATE TABLE lake.main.a AS SELECT range AS i FROM range(6)")
    path, = build.freeze(work, target, published=url)["main.a"]
    original = data / path
    old = Path(path).with_name("previous.parquet").as_posix()
    (host / old).parent.mkdir(parents=True)
    shutil.copyfile(original, host / old)
    size = original.stat().st_size
    digest = "sha256:" + sha256_file(original)

    def freeze(name: str, key: str, checksum: str) -> list[str]:
        return build.freeze(work, target, published=url, data=data,
                            previous_files={name: {key: (size, checksum)}})["main.a"]

    assert freeze("main.b", old, digest) == [path]
    assert freeze("main.a", old, "sha256:" + "0" * 64) == [path]
    assert freeze("main.a", "../" + old, digest) == [path]
    assert freeze("main.a", old, digest) == [old]
    assert original.is_file()
    resumed = tmp_path / "next.sqlite"
    build.start(resumed, data=tmp_path / "fresh", published=url, source=target)
    with duckdb.connect() as db:
        db.execute("LOAD ducklake; LOAD sqlite")
        db.execute(build._attach(resumed, (tmp_path / "fresh").as_posix() + "/", sqlite=True, version="1.0"))
        assert db.execute("SELECT i FROM lake.main.a ORDER BY i").fetchall() == [(i,) for i in range(6)]
    assert build.freeze(work, target, published=url)["main.a"] == [path]
    write(work, "DELETE FROM lake.main.a WHERE i=2")
    assert old not in freeze("main.a", old, digest)


def test_reuse_preserves_duplicate_files(tmp_path: Path) -> None:
    from fdl.disk import sha256_file

    work, data = tmp_path / "work.sqlite", tmp_path / "tables"
    target = tmp_path / "frozen.db"
    url = "https://example.org/tables/"
    build.start(work, data=data, published=url)
    write(work, "CREATE TABLE lake.main.a AS SELECT 1 AS i")
    write(work, "INSERT INTO lake.main.a VALUES (1)")
    paths = build.freeze(work, target, published=url)["main.a"]
    assert len(paths) == 2
    first = data / paths[0]
    shutil.copyfile(first, data / paths[1])
    old = Path(paths[0]).with_name("old.parquet").as_posix()
    previous = {"main.a": {old: (first.stat().st_size, "sha256:" + sha256_file(first))}}
    result = build.freeze(work, target, published=url, data=data, previous_files=previous)["main.a"]
    assert len(set(result)) == 2 and result.count(old) == 1
