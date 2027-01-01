"""Changed tables retain their key diagnostics, value order and profile bins."""

from pathlib import Path

import duckdb
import pytest

from fdl import keys, profile
from fdl.ducklake import Catalog
from fdl.project import Project


def test_ducklake_checks_and_profiles_share_catalog_lookup(tmp_path: Path) -> None:
    catalog = Catalog(tmp_path / "metadata.db", tmp_path / "tables")
    with duckdb.connect() as writer:
        writer.execute(
            f"ATTACH 'ducklake:{catalog.path}' AS lake "
            f"(DATA_PATH '{catalog.data}/', DATA_INLINING_ROW_LIMIT 0)"
        )
        writer.execute(
            "CREATE TABLE lake.items AS SELECT * FROM (VALUES "
            "(NULL, 1), (NULL, 1), (2, NULL), (4, 2), (4, 2), (3, 2), (3, 2), (99, 99)"
            ") t(n, key)"
        )
        writer.execute("DELETE FROM lake.items WHERE n = 99")
    fields = [{"name": name, "fdl:type": "int"} for name in ("n", "key")]
    table = {"name": "main.items", "schema": {"fields": fields}}
    source = profile.Source.open(Project(tmp_path), catalog)
    statements: list[str] = []
    db = source.db

    class Recorder:
        def execute(self, sql, *args):
            statements.append(sql)
            return db.execute(sql, *args)

    source.db = Recorder()
    try:
        repeated = "2 values of (n, key) repeat, in 4 rows, such as (3, 2), (4, 2)"
        assert keys._violations(source, table, ["n", "key"], True) == [
            "(n, key) is empty in 3 rows",
            repeated,
        ]
        assert sum("FROM lake." in sql for sql in statements) == 1
        assert keys._violations(source, table, ["n", "key"], False) == [repeated]
        result = source.profile(table)
        assert result["rows"] == 7
        assert result["head"] == [
            {"n": n, "key": k}
            for n, k in [(None, 1), (None, 1), (2, None), (4, 2), (4, 2), (3, 2), (3, 2)]
        ]
        assert sum("duckdb_tables()" in sql for sql in statements) == 1
        assert sum("histogram(" in sql for sql in statements) == 1
        assert not any("count(DISTINCT" in sql for sql in statements)
        n, key = result["columns"]
        assert [b["count"] for b in n["histogram"]] == [1, 2, 2]
        assert [b["count"] for b in key["histogram"]] == [2, 4]
        assert [b["start"] for b in n["histogram"]] == pytest.approx([2.0, 3.0, 3.9])
    finally:
        db.close()


def test_top_values_require_an_exact_lower_bound(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with duckdb.connect() as db:
        source = profile.Source(db, Project(tmp_path), False, False)
        col = profile._Column("x", "long", profile._Kind.NUMERIC)
        out = {}
        source._values("(SELECT i AS x FROM range(12) r(i))", col, 3000, out)
        assert out["distinct_count"] == len(out["values"]) == 12
        source._values("(SELECT i AS x FROM range(2001) r(i))", col, 2001, out, exact=True)
        assert out["distinct_count"] == 2001
        assert [v["value"] for v in out["values"]] == sorted(map(str, range(2001)))[:10]

        monkeypatch.setattr(source, "relation", lambda _: "(SELECT NULL::DOUBLE AS x)")
        table = {"schema": {"fields": [{"name": "x", "fdl:type": "double"}]}}
        summary = source.profile(table)["columns"][0]
        assert summary["null_count"] == 1
        assert summary["distinct_count"] == 0
        assert summary["values"] == summary["histogram"] == []


def test_checked_single_key_reuses_uniqueness_for_top_values(tmp_path, monkeypatch):
    project = Project(tmp_path)
    sources = profile.Sources(project)
    fields = [{"name": "code", "type": "string", "fdl:type": "string"}]
    table = {"type": "table", "name": "main.t", "schema": {"fields": fields, "primaryKey": ["code"]}}
    sources.set_tables({"main.t": []}, resources=[table])
    source = sources.of(table)
    try:
        assert not source._spatial
        monkeypatch.setattr(source, "relation", lambda _: "(SELECT i::VARCHAR AS code FROM range(2500) t(i))")
        before = source.profile(table)
        assert source.checked_primary == {}
        keys.check([table], None, sources)
        assert source.checked_primary == {"main.t": "code"}

        def unexpected(*args, **kwargs):
            raise AssertionError("should not count verified unique groups twice")

        monkeypatch.setattr(source, "_values", unexpected)
        assert before == source.profile(table)
        assert before["columns"][0]["distinct_count"] == 2500
        monkeypatch.setattr(profile, "EXACT_DISTINCT_ROWS", 1000)
        assert source.profile(table)["columns"][0]["distinct_count"] == max(
            2001, source.db.execute("SELECT approx_count_distinct(code) FROM " + source.relation(table)).fetchone()[0]
        )
    finally:
        sources.close()


def test_histogram_pairs_skip_empty_columns_and_keep_odd_tail(tmp_path):
    with duckdb.connect() as db:
        source = profile.Source(db, Project(tmp_path), False, False)
        source.relation = lambda _: "(SELECT i a, NULL::INT b, 5 c, -i d FROM range(3) t(i))"
        fields = [{"name": n, "fdl:type": "long"} for n in "abcd"]
        result = source.profile({"schema": {"fields": fields}})
        a, b, c, d = [col["histogram"] for col in result["columns"]]
        assert [v["count"] for v in a] == [1, 1, 1]
        assert b == []
        assert c == [{"start": 5.0, "end": 6.0, "count": 3}]
        assert d[0]["start"] == -2
        assert sum(v["count"] for v in d) == 3
