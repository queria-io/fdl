"""Local imports exercise the real DuckLake writer, including rollback."""

from pathlib import Path

import duckdb
import pytest

from fdl import add, ducklake
from fdl.errors import FdlError
from fdl.project import Project, init_project
from fdl.sql import sql_string


def test_replace_by_name_preserves_nested_ids_and_rejects_lossy_changes(tmp_path: Path) -> None:
    init_project(tmp_path, "sales")
    project = Project.open(tmp_path)
    before = project.source()
    path = tmp_path / "sales.parquet"

    def put(sql: str) -> None:
        with duckdb.connect() as db:
            db.execute(f"COPY ({sql}) TO ? (FORMAT PARQUET)", [str(path)])
        add.add(project, path, replace=True)

    def current() -> tuple[list, list]:
        with duckdb.connect(str(tmp_path / ducklake.MANAGED), read_only=True) as db:
            columns = db.execute(
                "SELECT column_id, column_name FROM ducklake_column "
                "WHERE end_snapshot IS NULL ORDER BY column_id"
            ).fetchall()
            files = db.execute(
                "SELECT data_file_id, path FROM ducklake_data_file WHERE end_snapshot IS NULL"
            ).fetchall()
            return columns, files

    put("SELECT 1 AS id, {'amount': 1.20} AS payload")
    columns, files = current()
    assert columns == [(1, "id"), (2, "payload"), (3, "amount")]
    put("SELECT {'amount': 1.20} AS payload, 1 AS id")
    assert current() == (columns, files)
    put("SELECT {'amount': 1.25} AS payload, 2 AS id, 5 AS tax")
    updated, new_files = current()
    assert updated == columns + [(4, "tax")]
    assert files != new_files

    # The failed cast happens after DELETE and the first schema change.
    with pytest.raises(FdlError, match="Cannot change type"):
        put("SELECT 1 AS extra, 'non-numeric' AS id")
    assert current() == (updated, new_files)
    with duckdb.connect() as db:
        db.execute(f"ATTACH {sql_string('ducklake:' + (tmp_path / ducklake.MANAGED).as_posix())} AS l (READ_ONLY)")
        assert db.execute("SELECT id, payload.amount * 100, tax FROM l.sales").fetchall() == [(2, 125, 5)]
    assert project.source() == before


def test_identical_reimport_never_confuses_null_rows_with_missing_rows(tmp_path: Path) -> None:
    init_project(tmp_path, "sales")
    project = Project.open(tmp_path)
    path = tmp_path / "sales.parquet"
    for n in (1, 2, 1):
        with duckdb.connect() as db:
            db.execute(f"COPY (SELECT NULL::INTEGER AS a FROM range({n})) TO ? (FORMAT PARQUET)", [str(path)])
        add.add(project, path, replace=True)
        with duckdb.connect() as db:
            db.execute(f"ATTACH {sql_string('ducklake:' + (tmp_path / ducklake.MANAGED).as_posix())} AS l (READ_ONLY)")
            assert db.execute("SELECT count(*) FROM l.sales").fetchone() == (n,)


def test_external_catalog_is_never_modified_by_table_commands(tmp_path: Path) -> None:
    root = tmp_path / "shop"
    init_project(root, "shop")
    project = Project.open(root)
    project.write_settings({"ducklake": {"catalog": "../other.db"}})
    other = tmp_path / "other.db"
    other.write_bytes(b"external")
    csv = tmp_path / "sales.csv"
    csv.write_text("id\n1\n", encoding="utf-8")
    with pytest.raises(FdlError, match="outside the project"):
        add.add(project, csv)
    with pytest.raises(FdlError, match="outside the project"):
        add.remove(project, "sales")
    assert other.read_bytes() == b"external"


def test_table_add_requires_explicit_replacement(tmp_path: Path) -> None:
    import fdl as api
    from test_lifecycle_full import fdl, run

    fdl(tmp_path, ["init", "--name", "test"])
    path = tmp_path / "items.csv"
    path.write_text("id,prior\n1,a\n2,b\n", encoding="utf-8")
    args = ["table", "add", str(path)]
    fdl(tmp_path, args)
    path.write_text("id,afterwards\n3,c\n", encoding="utf-8")
    refused = run(tmp_path, args)
    assert refused.returncode != 0
    assert "main.items" in refused.stderr and "--replace" in refused.stderr
    with api.connect(tmp_path) as db:
        assert db.execute("SELECT * FROM items ORDER BY id").fetchall() == [(1, "a"), (2, "b")]
    replaced = fdl(tmp_path, [*args, "--replace"])
    assert "rows: 2 -> 1" in replaced
    assert "dropped column prior" in replaced
    assert "added column afterwards" in replaced
    with api.connect(tmp_path) as db:
        assert db.execute("SELECT id, afterwards FROM items").fetchall() == [(3, "c")]


def test_check_allows_external_catalog_without_local_data(tmp_path: Path) -> None:
    from test_lifecycle_full import fdl

    fdl(tmp_path, ["init", "--name", "test"])
    fdl(tmp_path, ["config", "ducklake", ".fdl/work.sqlite", "--path", "tables/"])
    path = tmp_path / "items.csv"
    path.write_text("id\n1\n", encoding="utf-8")
    fdl(tmp_path, ["table", "add", str(path)])
    next((tmp_path / "tables").rglob("*.parquet")).unlink()
    fdl(tmp_path, ["check"])
