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
        add.add(project, path)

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
        add.add(project, path)
        with duckdb.connect() as db:
            db.execute(f"ATTACH {sql_string('ducklake:' + (tmp_path / ducklake.MANAGED).as_posix())} AS l (READ_ONLY)")
            assert db.execute("SELECT count(*) FROM l.sales").fetchone() == (n,)


def test_external_catalog_is_never_modified_by_table_commands(tmp_path: Path) -> None:
    root = tmp_path / "shop"
    init_project(root, "shop")
    project = Project.open(root)
    source = project.source()
    source["fdl:ducklake"] = {"catalog": "../other.db"}
    project.write_source(source)
    other = tmp_path / "other.db"
    other.write_bytes(b"external")
    csv = tmp_path / "sales.csv"
    csv.write_text("id\n1\n", encoding="utf-8")
    with pytest.raises(FdlError, match="outside the project"):
        add.add(project, csv)
    with pytest.raises(FdlError, match="outside the project"):
        add.remove(project, "sales")
    assert other.read_bytes() == b"external"
