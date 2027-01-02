"""Import all records, including fields that appear after DuckDB's default sample."""

from decimal import Decimal

import duckdb

from fdl import add, ducklake
from fdl.project import Project, init_project
from fdl.sql import sql_string


def test_late_csv_values_and_json_fields_survive_import(tmp_path):
    init_project(tmp_path, "sample")
    project = Project.open(tmp_path)
    csv = tmp_path / "mixed.csv"
    csv.write_text("id,code,postal\n" + "1,123,222\n" * 110000 + "2,ABC,001\n", encoding="utf-8")
    add.add(project, csv)
    events = tmp_path / "events.json"
    events.write_text('{"id":1}\n' * 110000 + '{"id":2,"extra":"end"}\n', encoding="utf-8")
    add.add(project, events)
    with duckdb.connect() as db:
        db.execute(f"ATTACH {sql_string('ducklake:' + (tmp_path / ducklake.MANAGED).as_posix())} AS l (READ_ONLY)")
        assert db.execute("SELECT code, postal FROM l.mixed WHERE id=2").fetchall() == [("ABC", "001")]
        assert db.execute("SELECT extra FROM l.events WHERE id=2").fetchall() == [("end",)]


def test_explicit_csv_types_are_used_before_numeric_conversion(tmp_path):
    init_project(tmp_path, "sample")
    source = tmp_path / "sales.csv"
    source.write_text("code,amount\n12345,9007199254740993.01\n", encoding="utf-8")
    add.add(Project.open(tmp_path), source, types=[add.typed("code=string"), add.typed("amount=DECIMAL(38,2)")])
    with duckdb.connect() as db:
        db.execute(f"ATTACH {sql_string('ducklake:' + (tmp_path / ducklake.MANAGED).as_posix())} AS l (READ_ONLY)")
        assert db.execute("SELECT * FROM l.sales").fetchall() == [("12345", Decimal("9007199254740993.01"))]


def test_import_uses_only_literal_path_and_file_columns(tmp_path):
    init_project(tmp_path, "sample")
    project = Project.open(tmp_path)
    folder = tmp_path / "region=private"
    folder.mkdir()
    for filename, value, amount in (("sales[1]", "public", 123), ("sales1", "other", 999)):
        (folder / f"{filename}.csv").write_text(f"region,amount\n{value},{amount}\n", encoding="utf-8")
        (folder / f"{filename}.json").write_text(
            f'{{"region":"{value}","amount":{amount}}}\n', encoding="utf-8"
        )
        path = sql_string((folder / f"{filename}.parquet").as_posix())
        with duckdb.connect() as db:
            db.execute(f"COPY (SELECT '{value}' AS region, {amount} AS amount) TO {path} (FORMAT PARQUET)")
    for suffix in ("csv", "json", "parquet"):
        add.add(project, folder / f"sales[1].{suffix}", name=f"sales_{suffix}")
    with duckdb.connect() as db:
        db.execute(f"ATTACH {sql_string('ducklake:' + (tmp_path / ducklake.MANAGED).as_posix())} AS l (READ_ONLY)")
        for suffix in ("csv", "json", "parquet"):
            assert db.execute(f"SELECT * FROM l.sales_{suffix}").fetchall() == [("public", 123)]
