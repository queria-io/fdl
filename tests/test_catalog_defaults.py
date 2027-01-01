"""Skip the default-value history joins only when there are no candidates."""

from pathlib import Path

import duckdb
import pytest

from fdl import ducklake
from fdl.errors import FdlError


def test_default_guard_rechecks_each_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "catalog.db"
    config = {"catalog": path.name}
    attach = (
        f"ATTACH 'ducklake:{path}' AS lake "
        f"(DATA_PATH '{tmp_path / 'tables'}/', DATA_INLINING_ROW_LIMIT 0)"
    )
    connect = duckdb.connect
    with connect() as db:
        db.execute(attach)
        db.execute("CREATE TABLE lake.items AS SELECT 1 AS id")
        db.execute("CREATE TABLE lake.more AS SELECT 1 AS id")

    statements = []

    class Recorder:
        def __init__(self):
            self.db = connect()

        def execute(self, sql):
            statements.append(sql)
            return self.db.execute(sql)

        def __getattr__(self, name):
            return getattr(self.db, name)

    monkeypatch.setattr(duckdb, "connect", Recorder)
    scans = {}
    ducklake.merge(tmp_path, config, {}, scans)
    assert set(scans) == {"main.items", "main.more"}
    assert not any("initial_default IS NOT NULL" in sql for sql in statements)

    with connect() as db:
        db.execute(attach)
        db.execute("ALTER TABLE lake.more ADD COLUMN extra INTEGER DEFAULT 0")
    with pytest.raises(FdlError, match="added with a default value"):
        ducklake.merge(tmp_path, config, {}, {})
