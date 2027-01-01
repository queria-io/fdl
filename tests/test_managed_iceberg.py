"""The editing catalog and frozen Iceberg commits have separate lifetimes."""

import json
import os
from pathlib import Path
import subprocess
import sys

import duckdb

from fdl.ducklake import MANAGED
from fdl.sql import sql_string


def test_rename_delete_and_recreation(tmp_path: Path) -> None:
    def cli(*args: str, fails: bool = False) -> str:
        result = subprocess.run(
            [str(Path(sys.executable).with_name("fdl")), *args], cwd=tmp_path,
            env=dict(os.environ, FDL_AUTHOR_NAME="Tester"), text=True, capture_output=True, timeout=60,
        )
        assert (result.returncode != 0) == fails, result.stderr
        return (result.stderr if fails else result.stdout).strip()

    def edit(statement: str) -> None:
        with duckdb.connect() as db:
            db.execute(
                f"ATTACH {sql_string('ducklake:' + str(tmp_path / MANAGED))} AS lake "
                "(DATA_INLINING_ROW_LIMIT 0)"
            )
            db.execute(statement)

    def metadata(commit: str) -> Path:
        return tmp_path / ".fdl" / "commits" / commit / "catalog/main.sales/metadata/v1.metadata.json"

    cli("init", "--name", "shop")
    original = (tmp_path / "datapackage.json").read_bytes()
    (tmp_path / "sales.csv").write_text("id,price,tax\n1,10,3\n2,15,4\n")
    cli("table", "add", "sales.csv")
    first = cli("commit")
    edit("ALTER TABLE lake.sales RENAME price TO amount")
    edit("ALTER TABLE lake.sales DROP tax")
    edit("DELETE FROM lake.sales WHERE id = 2")
    second = cli("commit")
    assert "nothing to commit" in cli("status")
    assert cli("diff", first, second) != "no difference"
    doc = json.loads(metadata(second).read_bytes())
    assert doc["last-column-id"] == 3
    assert [(field["name"], field["id"]) for field in doc["schemas"][0]["fields"]] == [
        ("id", 1), ("amount", 2),
    ]
    with duckdb.connect() as db:
        db.execute("LOAD iceberg")
        for commit, expected in [(first, [(1, 10, 3), (2, 15, 4)]), (second, [(1, 10)])]:
            assert db.execute("SELECT * FROM iceberg_scan(?) ORDER BY id", [str(metadata(commit))]).fetchall() == expected
    edit("CREATE OR REPLACE TABLE lake.sales AS SELECT 9 AS amount, 3 AS id")
    assert "different DuckLake identity" in cli("commit", fails=True)
    assert (tmp_path / ".fdl/HEAD").read_text().strip() == second
    assert (tmp_path / "datapackage.json").read_bytes() == original
