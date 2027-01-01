"""Table data comes from DuckLake. A named file can still have any format."""

import json
from pathlib import Path

import duckdb
import pytest
from jsonschema import Draft202012Validator

from test_lifecycle_full import V2_MANIFEST_SCHEMA, fdl, read_json, resource, run, write_json

SCHEMA = Draft202012Validator(read_json(V2_MANIFEST_SCHEMA.with_name("dataset.json")))


@pytest.mark.parametrize("table", [
    {"type": "table", "path": "orders.parquet"},
    {"schema": {}, "path": ["orders.parquet"]},
    {"fdl:files": []},
    {"fdl:lastColumnId": 7},
    {"schema": {"fields": [{"name": "id", "fdl:id": 1}]}},
    {"schema": {"fields": [{"name": "id", "fdl:type": "long"}]}},
    {"schema": {"fields": [{"name": "id", "type": "integer"}]}},
    {"data": [{"id": 1}]},
])
def test_source_schema_rejects_physical_table_properties(table: dict) -> None:
    source = {"name": "orders", "id": "019b76da-a800-7000-8000-000000000001",
              "resources": [{"name": "main.orders", **table}]}
    assert not SCHEMA.is_valid(source)


def test_direct_parquet_cannot_publish_even_if_a_working_table_exists(tmp_path: Path) -> None:
    root = tmp_path / "project"
    fdl(root, ["init"])
    fdl(root, ["host", "add", "../site"])
    raw = root / "orders.parquet"
    with duckdb.connect() as db:
        db.sql("SELECT 1::BIGINT AS id").write_parquet(str(raw), field_ids={"id": 1})
    source = root / "datapackage.json"
    package = read_json(source)
    legacy = {
        "name": "main.orders", "type": "table", "format": "parquet",
        "path": raw.name,
        "schema": {"fields": [{"name": "id", "type": "integer", "fdl:id": 1, "fdl:type": "long"}]},
    }

    def reject(table: dict) -> None:
        bad = {**package, "resources": [table]}
        assert not SCHEMA.is_valid(bad)
        write_json(source, bad)
        for cmd in (["check"], ["commit"], ["publish", "-m", "invalid"]):
            result = run(root, cmd)
            assert result.returncode != 0 and "resources/0" in result.stderr, result
            assert not (root / ".fdl/HEAD").exists()
            assert not (tmp_path / "site/datapackage.json").exists()

    reject(legacy)
    assert not (root / ".fdl/metadata.db").exists()

    write_json(source, package)
    fdl(root, ["table", "add", str(raw)])
    reject({"name": "main.orders", "schema": {"fields": [{"name": "id", "fdl:id": 42}]}})
    # A file with a Parquet extension is just a file when named explicitly.
    package["resources"] = [
        {"name": "main.orders", "schema": {"primaryKey": ["id"]}},
        {"name": "download", "path": raw.name},
    ]
    SCHEMA.validate(package)
    write_json(source, package)
    fdl(root, ["check"])
    fdl(root, ["publish"])
    site = tmp_path / "site"
    entry = read_json(site / "datapackage.json")["resources"][0]
    manifest = read_json(site / entry["path"])
    table = resource(manifest, "main.orders")
    assert "path" not in table and "fdl:files" not in table
    assert table["schema"]["primaryKey"] == ["id"]
    assert "fdl:id" not in table["schema"]["fields"][0]
    iceberg = read_json(site / "catalog" / entry["fdl:commit"] / "main.orders/metadata/v1.metadata.json")
    assert iceberg["schemas"][0]["fields"][0]["id"] == 1
    cid = entry["fdl:commit"]
    local = read_json(root / ".fdl/commits" / cid / "datapackage.json")
    assert resource(local, "main.orders") == table
    assert "fdl:lastColumnId" not in table
    for flags in ([], ["--to", "default"]):
        exported = resource(json.loads(fdl(root, ["export", *flags])), "main.orders")
        assert "fdl:lastColumnId" not in exported
        assert all("fdl:id" not in f and "fdl:type" not in f for f in exported["schema"]["fields"])

    assert (site / resource(manifest, "download")["path"]).read_bytes() == raw.read_bytes()


def test_inline_descriptions_need_no_column_types_for_metadata_export(tmp_path: Path) -> None:
    from fdl.descriptions import load_meta_only
    from fdl.project import Project

    project = Project(tmp_path)
    project.write_source({
        "name": "sample",
        "id": "019b76da-a800-7000-8000-000000000001",
        "resources": [{"name": "main.orders", "schema": {
            "primaryKey": ["id"], "fields": [{"name": "id", "title": "Order ID"}],
        }}],
    })
    table = resource(load_meta_only(project).manifest(), "main.orders")
    assert table["schema"]["primaryKey"] == ["id"]
    assert table["schema"]["fields"] == [{"name": "id", "title": "Order ID", "type": "any"}]
    assert not (tmp_path / ".fdl").exists()
