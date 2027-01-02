"""Resource controls must not change the profile or key contract."""

from pathlib import Path

import duckdb
import pytest

from fdl import keys, profile
from fdl.errors import FdlError
from fdl.project import Project


def test_numeric_grouping(tmp_path: Path) -> None:
    db = duckdb.connect()
    source = profile.Source(db, Project(tmp_path), False, False)
    for kind, sql_type, items in (
        ("double", "double", "'0', '-0', 'nan', '-nan', 'Infinity', '-Infinity', '1', '1'"),
        ("float", "float", "'0', '-0', '2', '10', '2'"),
        ("decimal(38,3)", "decimal(38,3)", "'123456789012345678901.123', '2', '10'"),
        ("long", "bigint", "'9223372036854775807', '2', '10'"),
    ):
        rel = f"(SELECT unnest([{items}, NULL])::{sql_type} AS x)"
        expected = db.execute(
            f"SELECT x::VARCHAR, count(*) FROM {rel} WHERE x IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1"
        ).fetchall()
        out = {}
        source._values(rel, profile._Column("x", kind, profile._Kind.NUMERIC), 0, out)
        assert out["values"] == [{"value": v, "count": n} for v, n in expected]
        assert out["distinct_count"] == len(expected)


def test_scan_budget_and_examples(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = Project(tmp_path)
    monkeypatch.setenv("FDL_SCAN_MEMORY_MIB", "bad")
    with pytest.raises(FdlError, match="FDL_SCAN_MEMORY_MIB"):
        profile.Sources(project)
    monkeypatch.setenv("FDL_SCAN_MEMORY_MIB", "512")
    source = profile.Source.open(project, None)
    db = source.db
    assert db.execute("SELECT current_setting('threads')").fetchone()[0] <= 4
    assert db.execute("SELECT current_setting('memory_limit')").fetchone()[0].startswith("512")
    monkeypatch.setattr(source, "relation", lambda _: "items")
    db.execute("CREATE TABLE items AS SELECT unnest([NULL,5,5,2,2,1,1,4,4,4]) AS k")
    assert keys._violations(source, {}, ["k"], True) == [
        "(k) is empty in 1 rows",
        "4 values of (k) repeat, in 9 rows, such as (4), (1), (2)",
    ]
    assert "geometry" not in profile._aggregate(
        profile._Column("geometry", "geometry", profile._Kind.GEOMETRY), 10
    )


def test_key_check_splits_when_memory_runs_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FDL_SCAN_MEMORY_MIB", "128")
    source = profile.Source.open(Project(tmp_path), None)
    # Without temporary files, one GROUP BY over every key does not fit.
    source.db.execute("SET max_temp_directory_size = '0KiB'")
    relation = """(
        SELECT i::DOUBLE AS k, 'x' AS s FROM range(6000000) t(i)
        UNION ALL SELECT unnest([-0.0, 5, 5, 7, 2, 2]), 'x'
        UNION ALL SELECT unnest([NULL, NULL]), 'x')"""
    monkeypatch.setattr(source, "relation", lambda _: relation)
    with pytest.raises(duckdb.OutOfMemoryException):
        source.db.execute(
            f"SELECT count(*) FROM (SELECT 1 FROM {relation} GROUP BY k, s HAVING count(*) > 1)"
        ).fetchall()
    assert keys._violations(source, {}, ["k", "s"], True) == [
        "(k, s) is empty in 2 rows",
        "4 values of (k, s) repeat, in 10 rows, such as (2.0, x), (5.0, x), (0.0, x)",
    ]


def test_key_check_stops_splitting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = profile.Source.open(Project(tmp_path), None)
    monkeypatch.setattr(source, "relation", lambda _: "range(10) t(k)")
    monkeypatch.setattr(
        source, "json", lambda _: (_ for _ in ()).throw(duckdb.OutOfMemoryException("full"))
    )
    with pytest.raises(duckdb.OutOfMemoryException, match="full"):
        keys._violations(source, {}, ["k"], True)
