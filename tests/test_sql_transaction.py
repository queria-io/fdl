"""A failed fdl sql invocation must leave the working tables unchanged."""

from io import StringIO
from pathlib import Path
import sys

import pytest

import fdl
from fdl import cli
from test_lifecycle_full import fdl as command, run


def test_failed_file_preserves_committed_table(tmp_path: Path) -> None:
    command(tmp_path, ["init", "--name", "test"])
    path = tmp_path / "build.sql"
    path.write_text("CREATE TABLE items AS SELECT * FROM range(3) t(id)", encoding="utf-8")
    command(tmp_path, ["sql", path.name])
    command(tmp_path, ["commit", "-m", "seed"])
    before = command(tmp_path, ["status"])
    for sql in (
        "DELETE FROM items; SELECT * FROM missing;",
        "ALTER TABLE items ADD COLUMN price INT; SELECT error('stop');",
        "DROP TABLE items; CREATE TABLE scratch(i INT); SELECT * FROM missing;",
        "UPDATE items SET id = 9; INSERT INTO items VALUES ('not a number');",
    ):
        path.write_text(sql, encoding="utf-8")
        failed = run(tmp_path, ["sql", path.name])
        assert failed.returncode and "Traceback" not in failed.stderr
        with fdl.connect(tmp_path) as db:
            assert db.execute("SELECT * FROM items ORDER BY id").fetchall() == [(0,), (1,), (2,)]
            assert db.execute("SHOW TABLES").fetchall() == [("items",)]
        assert command(tmp_path, ["status"]) == before


def test_stdin_is_one_transaction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    command(tmp_path, ["init", "--name", "test"])

    def execute(sql: str) -> None:
        monkeypatch.setattr(sys, "stdin", StringIO(sql))
        cli.main(["-C", str(tmp_path), "sql", "-"])

    execute("""
        CREATE TABLE t(i INT, label VARCHAR);
        INSERT INTO t VALUES (1, 'COMMIT;'), (2, 'ABORT');
        -- BEGIN; END;
        UPDATE t SET i=3 WHERE i=1;
        DELETE FROM t WHERE i=2;
    """)
    with pytest.raises(SystemExit) as failed:
        execute("INSERT INTO t VALUES (4, 'pending'); SELECT error('rollback probe');")
    assert failed.value.code == 1
    with fdl.connect(tmp_path) as db:
        assert db.execute("SELECT * FROM t").fetchall() == [(3, "COMMIT;")]


@pytest.mark.parametrize("statement", ["BEGIN", "START TRANSACTION", "COMMIT", "END", "ABORT", "ROLLBACK"])
def test_manual_control_rejected_before_execution(tmp_path: Path, statement: str) -> None:
    command(tmp_path, ["init", "--name", "test"])
    (tmp_path / "test.sql").write_text(
        f"COPY (SELECT 1) TO 'side.csv'; /* explicit */ {statement};", encoding="utf-8"
    )
    failed = run(tmp_path, ["sql", "test.sql"])
    assert failed.returncode and "fdl duckdb" in failed.stderr
    assert not (tmp_path / "side.csv").exists()
