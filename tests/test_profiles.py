"""Profiles: a summary of each table, made from the data at push."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest
from typer.testing import CliRunner

from fdl import catalog, layout, profiles, repo
from fdl.cli import app
from fdl.stores import LocalStore

runner = CliRunner()


def run(*args) -> str:
    result = runner.invoke(app, [str(a) for a in args])
    assert result.exit_code == 0, result.output
    return result.output


def commit(working, *args) -> str:
    return run("commit", working, *args) + run("push", working)


def write(working: Path, store: LocalStore, sql: str) -> None:
    con = duckdb.connect()
    for statement in catalog.attach_sql(working, alias="lake", data_path=repo.data_url(store)):
        if statement:
            con.execute(statement)
    con.execute(sql)
    con.close()


@pytest.fixture
def dataset(tmp_path: Path, monkeypatch):
    (tmp_path / "about").mkdir()
    monkeypatch.chdir(tmp_path / "about")
    remote, working = tmp_path / "remote", tmp_path / "lake.sqlite"
    run("init", remote)
    run("clone", remote, working)
    return LocalStore(remote), working


def profile_of(store: LocalStore, table: str = "towns") -> dict:
    head = repo.head(store)
    return json.loads(store.get(f"{layout.version_dir(head.id)}profiles/main/{table}.json"))


def test_a_commit_profiles_each_table(dataset) -> None:
    store, working = dataset
    write(
        working,
        store,
        "CREATE TABLE lake.main.towns AS SELECT i AS id, 'town ' || (i % 3) AS name, "
        "DATE '2020-01-01' + i::INTEGER AS day, i % 2 = 0 AS even FROM range(20) t(i)",
    )
    commit(working, "-m", "m", "--author", "t")
    got = profile_of(store)

    assert got["rows"] == 20
    assert len(got["head"]) == profiles.HEAD_ROWS
    by_name = {c["name"]: c for c in got["columns"]}
    assert by_name["id"]["min"] == 0 and by_name["id"]["max"] == 19
    assert by_name["name"]["distinct_count"] == 3
    assert {v["value"]: v["count"] for v in by_name["name"]["values"]} == {"town 0": 7, "town 1": 7, "town 2": 6}
    assert by_name["day"]["min"] == "2020-01-01"
    assert by_name["even"]["true_count"] == 10


def test_many_values_list_only_the_most_common(dataset) -> None:
    store, working = dataset
    write(working, store, f"CREATE TABLE lake.main.towns AS SELECT 'v' || i AS code FROM range({profiles.ALL_VALUES + 5}) t(i)")
    commit(working, "-m", "m", "--author", "t")
    code = profile_of(store)["columns"][0]
    assert len(code["values"]) == profiles.TOP_VALUES
    assert code["distinct_count"] > profiles.ALL_VALUES


def test_a_column_at_the_limit_lists_every_value(dataset) -> None:
    store, working = dataset
    write(working, store, f"CREATE TABLE lake.main.towns AS SELECT 'v' || i AS code FROM range({profiles.ALL_VALUES}) t(i)")
    commit(working, "-m", "m", "--author", "t")
    code = profile_of(store)["columns"][0]
    assert len(code["values"]) == code["distinct_count"] == profiles.ALL_VALUES


@pytest.mark.parametrize(
    ("values", "distinct", "kept"),
    [
        (3, 3, True),
        (profiles.TOP_VALUES, profiles.ALL_VALUES + 1, True),
        # Written under a lower limit: a short list of a column now listed whole.
        (profiles.TOP_VALUES, profiles.ALL_VALUES - 1, False),
        # Written under a higher limit: a whole list longer than now allowed.
        (profiles.ALL_VALUES + 1, profiles.ALL_VALUES + 1, False),
    ],
)
def test_a_profile_written_under_another_limit_is_made_again(values: int, distinct: int, kept: bool) -> None:
    table = {"fields": [{"name": "code", "type": "VARCHAR"}]}
    column = {"name": "code", "type": "VARCHAR", "distinct_count": distinct}
    column["values"] = [{"value": f"v{i}", "count": 1} for i in range(values)]
    previous = json.dumps({"rows": distinct, "columns": [column]}).encode()
    assert profiles.reusable(previous, table) is kept


def test_an_unchanged_table_keeps_its_parents_profile(dataset, monkeypatch) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT 1 AS id")
    write(working, store, "CREATE TABLE lake.main.other AS SELECT 1 AS id")
    commit(working, "-m", "m", "--author", "t")
    write(working, store, "INSERT INTO lake.main.other VALUES (2)")

    built: list[str] = []
    original = profiles.build

    def spy(working, wanted, **kwargs):
        wanted = list(wanted)
        built.extend(t["name"] for t in wanted)
        return original(working, wanted, **kwargs)

    monkeypatch.setattr(profiles, "build", spy)
    commit(working, "-m", "again", "--author", "t")
    assert built == ["other"]
    assert profile_of(store, "towns")["rows"] == 1
    assert profile_of(store, "other")["rows"] == 2


def test_a_column_dropped_and_added_again_is_profiled_again(dataset) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT i AS id, i AS c FROM range(5) t(i)")
    write(working, store, "CREATE TABLE lake.main.other AS SELECT 1 AS id")
    commit(working, "-m", "m", "--author", "t")
    # The same name and type, and the same data files, but a new column with no values.
    write(working, store, "ALTER TABLE lake.main.towns DROP COLUMN c")
    write(working, store, "ALTER TABLE lake.main.towns ADD COLUMN c BIGINT")
    write(working, store, "INSERT INTO lake.main.other VALUES (2)")
    commit(working, "-m", "again", "--author", "t")
    c = {column["name"]: column for column in profile_of(store)["columns"]}["c"]
    assert c.get("max") is None


def test_expiry_deletes_the_profiles(dataset) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT 1 AS id")
    commit(working, "-m", "m", "--author", "t")
    first = repo.head(store).id
    write(working, store, "INSERT INTO lake.main.towns VALUES (2)")
    commit(working, "-m", "again", "--author", "t")
    repo.expire(store, first)
    assert store.list(f"{layout.version_dir(first)}profiles/") == []


def test_a_geometry_column_gets_its_extent_and_a_sample(dataset) -> None:
    store, working = dataset
    try:
        duckdb.connect().execute("INSTALL spatial; LOAD spatial")
    except duckdb.Error:
        pytest.skip("no spatial extension")
    write(
        working,
        store,
        "INSTALL spatial; LOAD spatial; CREATE TABLE lake.main.towns AS "
        "SELECT i AS id, ST_Point(139 + i, 35) AS geom FROM range(3) t(i)",
    )
    commit(working, "-m", "m", "--author", "t")
    got = profile_of(store)
    assert got["geometry"]["column"] == "geom"
    assert got["geometry"]["count"] == 3
    assert got["geometry"]["bbox"] == [139, 35, 141, 35]
    assert got["geometry"]["types"] == ["POINT"]
    assert len(got["geometry"]["sample"]["features"]) == 3
    assert [r.keys() for r in got["head"]][0] == {"id"}


def test_profile_adds_the_profiles_a_pushed_version_lacks(dataset) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT i AS id FROM range(4) t(i)")
    write(working, store, "CREATE TABLE lake.main.other AS SELECT 1 AS id")
    commit(working, "-m", "m", "--author", "t")
    head = repo.head(store)
    kept = store.get(f"{layout.version_dir(head.id)}profiles/main/other.json")
    # A version made before its writer profiled: no profile for towns.
    (Path(store.url) / f"{layout.version_dir(head.id)}profiles/main/towns.json").unlink()

    output = run("profile", store.url)
    assert "put profiles/main/towns.json" in output
    assert "Profiled 1 table(s)" in output
    assert profile_of(store)["rows"] == 4
    assert store.get(f"{layout.version_dir(head.id)}profiles/main/other.json") == kept
    assert "Profiled 0 table(s)" in run("profile", store.url)


def test_push_no_profile_uploads_none(dataset) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT 1 AS id")
    run("commit", working, "-m", "m", "--author", "t")
    run("push", working, "--no-profile")
    assert store.list(f"{layout.version_dir(repo.head(store).id)}profiles/") == []
    assert "Profiled 1 table(s)" in run("profile", store.url)
    assert profile_of(store)["rows"] == 1


def test_push_skips_profiles_when_the_working_catalog_changed_after_the_commit(dataset) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT 1 AS id")
    run("commit", working, "-m", "m", "--author", "t")
    write(working, store, "INSERT INTO lake.main.towns VALUES (2)")
    result = runner.invoke(app, ["push", str(working)])
    assert result.exit_code == 0, result.output
    assert "changed after the commit" in result.output
    assert store.list(f"{layout.version_dir(repo.head(store).id)}profiles/") == []


def test_push_goes_without_profiles_when_the_working_catalog_is_gone(dataset) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT 1 AS id")
    run("commit", working, "-m", "m", "--author", "t")
    working.unlink()
    result = runner.invoke(app, ["push", str(working)])
    assert result.exit_code == 0, result.output
    assert "were not profiled" in result.output
    assert store.list(f"{layout.version_dir(repo.head(store).id)}profiles/") == []


def test_push_profiles_the_tables_a_stopped_push_left_without(dataset) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT 1 AS id")
    write(working, store, "CREATE TABLE lake.main.roads AS SELECT 1 AS id")
    run("commit", working, "-m", "m", "--author", "t")
    pending = next((working.parent / f"{working.name}.fdl" / "pending").iterdir())
    partial = pending / "profiles" / "main" / "towns.json"
    partial.parent.mkdir(parents=True)
    partial.write_bytes(b'{"rows": 1, "columns": []}')
    run("push", working)
    assert profile_of(store, "roads")["rows"] == 1


def test_a_view_is_profiled(dataset) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT i AS id FROM range(5) t(i)")
    write(working, store, "CREATE VIEW lake.main.big AS SELECT id FROM lake.main.towns WHERE id >= 2")
    commit(working, "-m", "m", "--author", "t")
    got = profile_of(store, "big")
    assert got["rows"] == 3
    assert got["columns"][0]["min"] == 2
    # Named as the table's column is: DuckLake's type name.
    assert got["columns"][0]["type"] == profile_of(store, "towns")["columns"][0]["type"] == "int64"


def _spy_builds(monkeypatch) -> list[str]:
    built: list[str] = []
    original = profiles.build

    def spy(working, wanted, **kwargs):
        wanted = list(wanted)
        built.extend(t["name"] for t in wanted)
        return original(working, wanted, **kwargs)

    monkeypatch.setattr(profiles, "build", spy)
    return built


def test_a_view_keeps_its_profile_only_while_no_table_changes(dataset, monkeypatch) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT 1 AS id")
    write(working, store, "CREATE VIEW lake.main.big AS SELECT id FROM lake.main.towns")
    commit(working, "-m", "m", "--author", "t")
    built = _spy_builds(monkeypatch)

    run("commit", working, "-m", "same", "--author", "t", "--allow-empty")
    run("push", working)
    assert built == []

    write(working, store, "INSERT INTO lake.main.towns VALUES (2)")
    commit(working, "-m", "again", "--author", "t")
    assert sorted(built) == ["big", "towns"]
    assert profile_of(store, "big")["rows"] == 2


def test_a_view_keeps_its_profile_when_only_a_table_it_does_not_read_changes(dataset, monkeypatch) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT 1 AS id")
    write(working, store, "CREATE TABLE lake.main.roads AS SELECT 1 AS id")
    write(working, store, "CREATE VIEW lake.main.big AS SELECT id FROM lake.main.towns")
    write(working, store, "CREATE VIEW lake.main.top AS WITH b AS (SELECT id FROM big) SELECT id FROM b")
    commit(working, "-m", "m", "--author", "t")
    built = _spy_builds(monkeypatch)

    write(working, store, "INSERT INTO lake.main.roads VALUES (2)")
    commit(working, "-m", "roads", "--author", "t")
    assert built == ["roads"]

    write(working, store, "INSERT INTO lake.main.towns VALUES (2)")
    commit(working, "-m", "towns", "--author", "t")
    assert sorted(built) == ["big", "roads", "top", "towns"]
    assert profile_of(store, "top")["rows"] == 2


def test_a_view_over_a_table_function_is_profiled_again_when_any_table_changes(dataset, monkeypatch) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT 1 AS id")
    write(working, store, "CREATE VIEW lake.main.numbers AS SELECT * FROM range(3)")
    commit(working, "-m", "m", "--author", "t")
    built = _spy_builds(monkeypatch)

    run("commit", working, "-m", "same", "--author", "t", "--allow-empty")
    run("push", working)
    assert built == []

    write(working, store, "INSERT INTO lake.main.towns VALUES (2)")
    commit(working, "-m", "towns", "--author", "t")
    assert sorted(built) == ["numbers", "towns"]


def test_a_view_over_a_view_is_profiled_again_when_that_view_changes(dataset, monkeypatch) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT i AS id FROM range(5) t(i)")
    write(working, store, "CREATE VIEW lake.main.big AS SELECT id FROM lake.main.towns WHERE id >= 2")
    write(working, store, "CREATE VIEW lake.main.top AS SELECT id FROM lake.main.big")
    commit(working, "-m", "m", "--author", "t")
    assert profile_of(store, "top")["rows"] == 3

    write(working, store, "CREATE OR REPLACE VIEW lake.main.big AS SELECT id FROM lake.main.towns WHERE id >= 4")
    commit(working, "-m", "again", "--author", "t")
    assert profile_of(store, "top")["rows"] == 1


def test_a_wide_table_is_measured_a_few_columns_at_a_time(dataset, monkeypatch) -> None:
    store, working = dataset
    monkeypatch.setattr(profiles, "COLUMNS_PER_QUERY", 2)
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT i AS a, i + 1 AS b, i + 2 AS c FROM range(3) t(i)")
    commit(working, "-m", "m", "--author", "t")
    assert [(c["name"], c["min"], c["max"]) for c in profile_of(store)["columns"]] == [
        ("a", 0, 2),
        ("b", 1, 3),
        ("c", 2, 4),
    ]


def test_a_table_or_view_with_profile_false_gets_no_profile(dataset, monkeypatch) -> None:
    store, working = dataset
    write(working, store, "CREATE TABLE lake.main.raw_towns AS SELECT 1 AS id")
    write(working, store, "CREATE VIEW lake.main.stg_towns AS SELECT id FROM lake.main.raw_towns")
    write(working, store, "CREATE TABLE lake.main.towns AS SELECT 1 AS id")
    run("table", working, "main.raw_towns", "--no-profile")
    run("table", working, "main.stg_towns", "--no-profile")
    built = _spy_builds(monkeypatch)
    commit(working, "-m", "m", "--author", "t")
    assert built == ["towns"]
    head = repo.head(store)
    assert store.list(f"{layout.version_dir(head.id)}profiles/") == [f"{layout.version_dir(head.id)}profiles/main/towns.json"]
    assert repo.missing_profiles(store, head) == []


def test_a_query_column_gets_ducklake_type_names() -> None:
    con = duckdb.connect()
    bound = con.sql(
        "SELECT 1::TINYINT a, 1::HUGEINT b, 1.5::DECIMAL(10,2) c, now() d, '{}'::JSON e, 1::DOUBLE f,"
        " {'k': 1, 'l': ['x']} g, map([1], ['x']) h, 'x' i"
    )
    got = [catalog.ducklake_column(n, t) for n, t in zip(bound.columns, bound.types)]
    assert got == [
        {"name": "a", "type": "int8"},
        {"name": "b", "type": "int128"},
        {"name": "c", "type": "decimal(10,2)"},
        {"name": "d", "type": "timestamptz"},
        {"name": "e", "type": "json"},
        {"name": "f", "type": "float64"},
        {
            "name": "g",
            "type": "struct",
            "children": [
                {"name": "k", "type": "int32"},
                {"name": "l", "type": "list", "children": [{"name": "element", "type": "varchar"}]},
            ],
        },
        {"name": "h", "type": "map", "children": [{"name": "key", "type": "int32"}, {"name": "value", "type": "varchar"}]},
        {"name": "i", "type": "varchar"},
    ]
