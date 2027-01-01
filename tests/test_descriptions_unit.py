"""Unit tests for fdl.descriptions, fdl.documents, and fdl.assets."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import duckdb
import pytest

from fdl import assets as assets_mod
from fdl import documents as doc_store
from fdl.descriptions import (
    Checked,
    Document,
    _Report as Report,
    _description_files as description_files,
    _hidden as hidden,
    _parse as parse,
    check_lockfile,
    check_manifest,
    constraints,
    dbt,
    dbt_keys,
    describes,
    load,
    load_meta_only,
    read,
    rules,
    validate_keys,
)
from fdl.descriptions.documents import Documents
from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.manifest import DataFile, MANIFEST_SCHEMA, Part, Snapshot, StoredFile
from fdl.project import Project
from fdl.uuidv7 import now_v7


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fixture(tmp_path: Path) -> Project:
    (tmp_path / "data.parquet").write_bytes(b"")
    project = Project(tmp_path)
    project.write_source(
        {
            "name": "test",
            "resources": [
                {
                    "name": "t",
                    "path": "data.parquet",
                    "schema": {
                        "fields": [
                            {"name": "id", "type": "integer"},
                            {"name": "file", "type": "string"},
                        ]
                    },
                }
            ],
        }
    )
    return project


def _errors(project: Project) -> str:
    settings = project.root / ".fdl/config.json"
    before = settings.read_bytes() if settings.exists() else None
    with pytest.raises(FdlError) as exc_info:
        read(project, None)
    if before is None:
        assert not settings.parent.exists()
    else:
        assert list(settings.parent.iterdir()) == [settings]
        assert settings.read_bytes() == before
    return str(exc_info.value)


def _check_rules(kind: str, record: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    rules.validate(kind, record, errs, [])
    return errs


def _check_cases(
    kind: str,
    base: dict[str, Any],
    cases: list[tuple[str, Any, Any]],
) -> None:
    record = copy.deepcopy(base)
    for key, good, bad in cases:
        record[key] = copy.deepcopy(good)
        assert _check_rules(kind, record) == [], f"expected valid for {key}={good!r}: {record}"
        record[key] = copy.deepcopy(bad)
        assert _check_rules(kind, record) != [], f"expected invalid for {key}={bad!r}: {record}"
        record.pop(key, None)


# ---------------------------------------------------------------------------
# rules.py tests
# ---------------------------------------------------------------------------


def test_rules_language_tags_and_calendar_dates() -> None:
    _check_cases(
        "dataset",
        {"name": "_custom"},
        [
            ("language", "zh-Hant-TW", "en-a-foo-a-bar"),
            ("description", {"en-GB": "a"}, {"de-1901-1901": "b"}),
            ("temporal_coverage", {"start": "2024-02-29"}, {"start": "2023-02-29"}),
            ("repository", "https://example.com/repo", "bad url"),
        ],
    )


def test_listing_settings_require_boolean(tmp_path: Path) -> None:
    project = _fixture(tmp_path)
    for bad in ("hidden", "visible", None, []):
        with pytest.raises(FdlError, match="listing/hideUndescribed"):
            project.write_settings({"listing": {"hideUndescribed": bad}})


def test_dbt_sql_option_requires_boolean(tmp_path: Path) -> None:
    project = _fixture(tmp_path)
    with pytest.raises(FdlError, match="dbt/sql"):
        project.write_settings({"dbt": {"manifest": "manifest.json", "sql": "yes"}})


def test_rules_dataset_vocabulary() -> None:
    _check_cases(
        "dataset",
        {"name": "sample"},
        [
            ("$schema", "https://fdl.queria.io/schemas/v2/dataset.json", "wrong"),
            ("title", {"zh-Hant": "資料"}, {"en_US": "bad"}),
            ("description", "text", {}),
            ("language", "ja-JP", "en_US"),
            ("keywords", {"en": ["word"]}, {"en": []}),
            ("topics", {"en": ["word"]}, {"en": []}),
            ("synonyms", ["one"], "one"),
            ("homepage", "https://example.org/", {"en": "url"}),
            ("update_frequency", "quarterly", "twice"),
            ("licenses", ["MIT", {"id": "x"}], [{"title": "blank"}]),
            ("sources", [{"id": "a", "title": "A"}], [{"id": ""}]),
            ("contributors", [{"id": "a"}], [{}]),
            ("contributors", [{"id": "a"}, {"id": "b"}], [{"id": "a"}, {"id": "a"}]),
            (
                "contributors",
                [{"id": "x", "roles": ["rightsHolder", "owner"]}],
                [{"id": "x", "roles": ["writer"]}],
            ),
            (
                "contributors",
                [{"id": "x", "roles": ["author"]}],
                [{"id": "x", "roles": ["author", "author"]}],
            ),
            ("spatial_coverage", ["JP", "JP-13", "131016"], ["JP-1234"]),
            ("spatial_coverage", ["001", "003", "150", "EU"], ["392"]),
            ("spatial_coverage", ["419"], ["199"]),
            ("temporal_coverage", {"start": 2020, "end": "2023-01-31"}, {"end": "2023-01-32"}),
            ("temporal_coverage", {"start": "2020-11", "end": None}, {"start": "2020-13"}),
            (
                "entities",
                [{"name": "a.b", "title": "B", "former_names": ["b"], "pattern": "[0-9]{3}"}],
                [{"title": "B"}],
            ),
            (
                "entities",
                [{"name": "a"}, {"name": "b"}],
                [{"name": "a"}, {"name": "b", "former_names": ["a"]}],
            ),
            (
                "entities",
                [{"name": "a", "register": {"table": "s.t", "column": "id"}}],
                [{"name": "a", "register": {"table": "t", "column": "id"}}],
            ),
            (
                "entities",
                [{"name": "a", "pattern": "[0-9]"}],
                [{"name": "a", "pattern": "[0-9"}],
            ),
            ("documents", ["a.md"], [""]),
            ("image", "a.png", ""),
        ],
    )


def test_rules_only_published_manifests_have_files() -> None:
    with pytest.raises(FdlError, match="unsupported FDL table property fdl:unknown"):
        rules.check_table_keys({"fdl:unknown": []})
    rules.check_table_keys({"fdl:profile": {}, "custom:label": "test"})

    manifest = {
        "$schema": MANIFEST_SCHEMA,
        "id": str(now_v7()),
        "name": "d",
        "fdl:commit": str(now_v7()),
        "created": "2026-01-01T00:00:00Z",
        "resources": [
            {
                "name": "main.t",
                "type": "table",
                "format": "parquet",
                "schema": {"fields": [{"name": "id", "type": "integer"}]},
            }
        ],
    }
    assert _check_rules("manifest", manifest) == []
    check_manifest(manifest)

    for key in ("type", "schema"):
        missing = copy.deepcopy(manifest)
        del missing["resources"][0][key]
        assert _check_rules("manifest", missing) != [], key

    # Only the published manifest has `path` and `fdl:files`.
    with_path = copy.deepcopy(manifest)
    with_path["resources"][0]["path"] = ["tables/main/t/1.parquet"]
    assert _check_rules("manifest", with_path) == []

    with_files = copy.deepcopy(manifest)
    with_files["resources"][0]["fdl:files"] = [
        {"path": "tables/main/t/1.parquet", "bytes": 12, "rows": 1}
    ]
    assert _check_rules("manifest", with_files) == []
    check_manifest(with_files)


def test_rules_schema_and_table_vocabulary() -> None:
    _check_cases(
        "schema",
        {"schema": "s"},
        [
            ("$schema", "https://fdl.queria.io/schemas/v2/schema.json", "wrong"),
            ("hidden", True, 0),
            ("description", {"fr": "A"}, {"fr": False}),
        ],
    )
    _check_cases(
        "table",
        {"table": "s.t"},
        [
            ("$schema", "https://fdl.queria.io/schemas/v2/table.json", "wrong"),
            ("primary_key", ["id", "type"], ["id", "id"]),
            ("columns", [{"name": "a", "entity": "jp.city"}], [{"name": "a", "entity": ""}]),
            (
                "columns",
                [{"name": "date", "dimension": "time"}],
                [{"name": "date", "dimension": "boolean"}],
            ),
            (
                "columns",
                [{"name": "a", "role": "measure", "unit": {"en": "people"}, "aggregate": "none"}],
                [{"name": "a", "role": "metric"}],
            ),
            (
                "columns",
                [{"name": "a", "role": "entity", "entity": "jp.city", "form": "name"}],
                [{"name": "a", "role": "entity", "entity": "jp.city", "form": "code"}],
            ),
            (
                "columns",
                [{"name": "date", "granularity": "year"}],
                [{"name": "date", "granularity": "annual"}],
            ),
            (
                "columns",
                [{"name": "a", "description": "x"}],
                [{"name": "a", "title_reading": "x"}],
            ),
            (
                "relations",
                [{"subject": "a", "property": "p", "object": "b"}],
                [],
            ),
            (
                "relations",
                [{"subject": "a", "property": "p", "object": "b"}],
                [{"subject": "a", "property": "p", "object": "b", "note": "x"}],
            ),
            (
                "relations",
                [{"subject": "a", "property": "p", "object": "b"}],
                [{"subject": "a", "object": "b"}],
            ),
            ("metrics", [{"name": "n", "agg": "count"}], [{"name": "n", "agg": "avg"}]),
            (
                "metrics",
                [{"name": "n", "description": "size"}],
                [{"name": "n", "description": {"en": "size"}}],
            ),
        ],
    )
    for bad in ({"table": "t"}, {"table": "s.t", "schema": "s"}, {"name": "s.t"}):
        assert _check_rules("table", bad) != []
    for key in ("title_reading", "issued", "distributions", "sql", "depends_on"):
        for kind, base in (
            ("dataset", {"name": "sample"}),
            ("schema", {"schema": "s"}),
            ("table", {"table": "s.t"}),
        ):
            rec = dict(base)
            rec[key] = "unused"
            assert _check_rules(kind, rec) != [], rec


def test_rules_preserves_language_maps_and_metric_text() -> None:
    record = {
        "title": "a",
        "topics": ["b"],
        "synonyms": [],
        "columns": [{"name": "n", "title": {"en": "x"}, "description": "d"}],
        "metrics": [{"name": "m", "description": "d"}],
    }
    rules.normalize("table", record, "ja")
    assert record == {
        "title": {"ja": "a"},
        "keywords": {"ja": ["b"]},
        "columns": [{"name": "n", "title": {"en": "x"}, "description": {"ja": "d"}}],
        "metrics": [{"name": "m", "description": "d"}],
    }


def test_rules_reports_paths_without_printing_dataset() -> None:
    errs = _check_rules("dataset", {"issued": "2020", "resources": [{"name": "sample"}]})
    assert len(errs) == 2
    assert any(e.startswith("/issued:") for e in errs)
    assert any(e.startswith("/name:") for e in errs)
    assert "sample" not in " ".join(errs)


def test_rules_diagnostics_keep_warnings_nonfatal() -> None:
    record = {
        "table": "s.t",
        "metrics": [{"name": "metric"}],
        "columns": [
            {"name": "a", "entity": "custom"},
            {"name": "b", "entity": "jp.prefecture"},
        ],
        "primary_key": ["id"],
    }
    errs: list[str] = []
    warns: list[str] = []
    rules.validate("table", record, errs, warns)
    assert errs == []
    assert len(warns) == 1
    assert len(_check_rules("dataset", {"name": "s", "language": "!", "image": "", "topics": True})) == 3


def test_rules_columns_have_one_role() -> None:
    def _role(col: dict[str, Any]) -> tuple[Any, list[str]]:
        table = {"columns": [copy.deepcopy(col)]}
        errs = rules.roles(table)
        assert "dimension" not in table["columns"][0]
        return table["columns"][0].get("role"), errs

    for col, expected in (
        ({"name": "a"}, None),
        ({"name": "a", "entity": "x"}, "entity"),
        ({"name": "a", "dimension": "categorical"}, "category"),
        ({"name": "a", "dimension": "time", "granularity": "year"}, "time"),
        ({"name": "a", "unit": "JPY"}, "measure"),
        ({"name": "a", "role": "category"}, "category"),
        ({"name": "a", "role": "time", "dimension": "time"}, "time"),
        ({"name": "a", "entity": "x", "dimension": "categorical"}, "entity"),
    ):
        assert _role(col) == (expected, [])

    for col, prefix in (
        ({"name": "a", "role": "category", "entity": "x"}, "/columns/0/entity:"),
        ({"name": "a", "role": "measure", "dimension": "categorical"}, "/columns/0/dimension:"),
        ({"name": "a", "role": "category", "granularity": "year"}, "/columns/0/granularity:"),
        ({"name": "a", "entity": "x", "aggregate": "sum"}, "/columns/0/aggregate:"),
        ({"name": "a", "entity": "x", "dimension": "time"}, "/columns/0/dimension:"),
        ({"name": "a", "role": "entity"}, "/columns/0/entity:"),
    ):
        errs = _role(col)[1]
        assert len(errs) == 1, errs
        assert errs[0].startswith(prefix), errs


def test_rules_register_alone_does_not_describe_entity() -> None:
    reg = {"table": "s.t", "column": "id"}
    assert describes({"name": "a"})
    assert describes({"name": "a", "title": "A", "register": reg})
    assert not describes({"name": "a", "register": reg})


def test_rules_expands_ids_and_warns_on_known_license_override() -> None:
    root = {"sources": ["x"], "licenses": ["custom", {"id": "CC0-1.0", "title": "mine"}]}
    table = {"sources": [{"id": "x", "title": "title"}], "licenses": [{"id": "custom", "url": "url"}, "other"]}
    errs: list[str] = []
    warns: list[str] = []
    for key in ("licenses", "sources"):
        rules.resolve_key(key, [("root", root), ("table", table)], errs, warns)
    assert errs == []
    assert len(warns) == 1
    assert root["sources"] == table["sources"]
    assert root["licenses"][0] == table["licenses"][0]
    assert table["licenses"][1] == {"id": "other"}
    assert root["licenses"][1]["title"] == "CC0 1.0 Universal"


def test_rules_conflicts_and_unresolved_ids() -> None:
    root = {
        "sources": ["missing", {"id": "x", "title": "a"}],
        "licenses": [{"id": "custom", "title": "a"}],
    }
    table = {
        "sources": [{"id": "x", "title": "b"}],
        "licenses": [{"id": "custom", "title": "b"}],
    }
    errs: list[str] = []
    for key in ("licenses", "sources"):
        rules.resolve_key(key, [("root", root), ("table", table)], errs, [])
    assert len(errs) == 3
    assert any("missing" in e for e in errs)


# ---------------------------------------------------------------------------
# constraints.py tests
# ---------------------------------------------------------------------------


def test_constraints_legacy_self_reference_and_merge(tmp_path: Path) -> None:
    p = Project(tmp_path)
    (tmp_path / "t.parquet").write_bytes(b"")
    p.write_source(
        {
            "name": "tree",
            "resources": [
                {
                    "name": "t",
                    "path": "t.parquet",
                    "schema": {
                        "fields": [
                            {"name": "id", "type": "integer"},
                            {"name": "parent", "type": "integer"},
                            {"name": "code", "type": "string"},
                        ],
                        "primaryKey": "id",
                        "foreignKeys": [
                            {
                                "fields": "parent",
                                "reference": {"resource": "", "fields": "ID"},
                            }
                        ],
                    },
                }
            ],
        }
    )
    yaml_file = tmp_path / "t.fdl.yml"
    yaml_file.write_text("table: main.t\nunique_keys: [[CODE]]", encoding="utf-8")
    m = read(p, None).manifest()
    schema = m["resources"][0]["schema"]
    assert schema["foreignKeys"] == [{"fields": ["parent"], "reference": {"fields": ["id"]}}]
    assert schema["uniqueKeys"] == [["code"]]

    yaml_file.write_text(
        "table: main.t\nforeign_keys: [{fields: [PARENT], reference: {fields: [id]}}]",
        encoding="utf-8",
    )
    err = _errors(p)
    assert "duplicate" in err and "datapackage.json" in err and "t.fdl.yml" in err


def test_constraints_reject_invalid_links_without_data() -> None:
    table = {
        "name": "t",
        "schema": {
            "fields": [
                {"name": "id", "type": "integer"},
                {"name": "txt", "type": "string"},
            ],
            "primaryKey": ["id"],
        },
    }
    for fields, reference, msg in (
        (["id"], {"fields": ["id"], "resource": "gone"}, "unknown foreign key target"),
        (["id"], {"fields": ["id", "txt"]}, "column counts"),
        (["missing"], {"fields": ["id"]}, "unknown key column"),
        (["txt"], {"fields": ["id"]}, "incompatible key types"),
        (["txt"], {"fields": ["txt"]}, "no primary or unique key"),
    ):
        t = copy.deepcopy(table)
        t["schema"]["foreignKeys"] = [{"fields": fields, "reference": reference}]
        with pytest.raises(FdlError) as exc_info:
            validate_keys([t])
        assert msg in str(exc_info.value)


# ---------------------------------------------------------------------------
# dbt.py & dbt_keys.py tests
# ---------------------------------------------------------------------------


def _dbt_model_node() -> dict[str, Any]:
    return {
        "resource_type": "model",
        "schema": "main",
        "name": "orders",
        "alias": "sales",
        "original_file_path": "models/orders.sql",
        "compiled_code": "SELECT 1",
        "config": {"materialized": "table", "meta": {"title": {"en": "Sales"}, "other": True}},
        "description": "Orders by item",
        "columns": {
            "id": {
                "name": "id",
                "description": "",
                "config": {"meta": {"title": "ID", "asset": False}},
                "entity": {"name": "jp.city"},
                "constraints": [{"type": "primary_key"}],
            },
            "month": {"name": "month", "dimension": {"type": "time"}, "granularity": "month"},
            "kind": {"name": "kind", "dimension": "categorical", "description": "Item type"},
        },
    }


def test_dbt_reads_model_column_and_constraint_properties() -> None:
    errs: list[str] = []
    manifest = {"nodes": {"model.shop.orders": _dbt_model_node()}}
    result = dbt.extract(manifest, errs, [], False, None)
    assert errs == []
    assert result[0][0] == "nodes.model.shop.orders"
    assert result[0][1] == {
        "table": "main.sales",
        "materialized": "table",
        "source_path": "models/orders.sql",
        "title": {"en": "Sales"},
        "description": "Orders by item",
        "primary_key": ["id"],
        "columns": [
            {"name": "id", "title": "ID", "asset": False, "entity": "jp.city"},
            {"name": "month", "dimension": "time", "granularity": "month"},
            {"name": "kind", "dimension": "categorical", "description": "Item type"},
        ],
    }


def test_dbt_matches_simple_metrics() -> None:
    errs: list[str] = []
    manifest = {
        "nodes": {"model.shop.orders": _dbt_model_node()},
        "semantic_models": {
            "semantic_model.shop.sales": {
                "name": "sales",
                "depends_on": {"nodes": ["model.shop.orders"]},
            }
        },
        "metrics": {
            "gross": {
                "name": "gross",
                "description": "Gross sales",
                "type": "simple",
                "type_params": {
                    "expr": "quantity * price",
                    "metric_aggregation_params": {"semantic_model": "sales", "agg": "sum"},
                },
            },
            "ratio": {
                "type": "ratio",
                "type_params": {"metric_aggregation_params": {"semantic_model": "sales"}},
            },
            "other": {
                "type": "simple",
                "type_params": {"metric_aggregation_params": {"semantic_model": "other"}},
            },
        },
    }
    result = dbt.extract(manifest, errs, [], False, None)
    assert errs == []
    assert result[0][1]["metrics"] == [
        {"name": "gross", "description": "Gross sales", "agg": "sum", "expr": "quantity * price"}
    ]


def test_dbt_composite_keys_and_duplicates() -> None:
    node = _dbt_model_node()
    node["columns"]["id"]["constraints"] = []
    node["constraints"] = [{"type": "primary_key", "columns": ["id", "month"]}]
    errs: list[str] = []
    val = dbt.model(node, "nodes.m", errs)
    assert val["primary_key"] == ["id", "month"]
    assert errs == []

    node["columns"]["id"]["constraints"] = [{"type": "primary_key"}]
    node["config"]["meta"]["primary_key"] = ["id"]
    dbt.model(node, "nodes.m", errs)
    for path in (
        "nodes.m.columns.id.constraints[0]",
        "nodes.m.constraints[0]",
        "nodes.m.config.meta.primary_key",
    ):
        assert path in errs[0]


def test_dbt_skips_disabled_ephemeral_and_non_model() -> None:
    manifest: dict[str, Any] = {"nodes": {}}
    for i, kind in enumerate(["view", "incremental", "ephemeral", "table", "table"]):
        node = _dbt_model_node()
        node["config"]["materialized"] = kind
        node["config"]["enabled"] = i != 3
        if i == 4:
            node["resource_type"] = "seed"
        manifest["nodes"][str(i)] = node
    found = dbt.extract(manifest, [], [], False, None)
    assert len(found) == 2
    assert found[0][1]["materialized"] == "view"
    assert found[1][1]["materialized"] == "incremental"


def test_dbt_rejects_removed_meta_and_invalid_descriptions() -> None:
    node = _dbt_model_node()
    node["description"] = {"en": "Sales"}
    node["columns"]["id"]["config"]["meta"]["title_reading"] = "ID"
    node["config"]["meta"]["issued"] = "2000-01-01"
    errs: list[str] = []
    dbt.model(node, "nodes.m", errs)
    assert len(errs) == 3
    assert any("nodes.m.columns.id.config.meta.title_reading" in e for e in errs)
    errs.clear()
    dbt.extract({"nodes": []}, errs, [], False, None)
    assert len(errs) == 1


def _dbt_keys_fixture() -> tuple[dict[str, Any], dict[str, Any]]:
    manifest = {
        "nodes": {
            "model.ex.parent": {
                "resource_type": "model",
                "package_name": "ex",
                "name": "parent",
                "alias": "companies",
                "schema": "main",
                "relation_name": '"store"."main"."companies"',
                "config": {"materialized": "table"},
                "columns": {"code": {"name": "code", "constraints": [{"type": "unique"}]}},
            },
            "model.ex.child": {
                "resource_type": "model",
                "name": "child",
                "schema": "main",
                "config": {"materialized": "incremental", "unique_key": "ignored"},
                "depends_on": {"nodes": ["model.ex.parent"]},
                "constraints": [
                    {"type": "unique", "columns": ["firm", "yr"]},
                    {
                        "type": "foreign_key",
                        "columns": ["firm", "yr"],
                        "to": "ref('parent')",
                        "to_columns": ["id", "year"],
                    },
                ],
                "columns": {
                    "code": {
                        "name": "code",
                        "constraints": [
                            {
                                "type": "foreign_key",
                                "to": "ref('parent')",
                                "to_columns": ["code"],
                            }
                        ],
                    }
                },
            },
        }
    }
    dataset = {
        "resources": [
            {"name": "main.child", "schema": {"fields": [{"name": "firm"}, {"name": "yr"}, {"name": "code"}]}},
            {"name": "main.companies", "schema": {"fields": [{"name": "id"}, {"name": "year"}, {"name": "code"}]}},
        ]
    }
    return manifest, dataset


def test_dbt_keys_native_opt_in_and_resolution() -> None:
    manifest, dataset = _dbt_keys_fixture()
    errs: list[str] = []
    warns: list[str] = []
    off = dbt.extract(manifest, errs, warns, False, dataset)
    assert all("unique_keys" not in v and "foreign_keys" not in v for _, v in off)
    assert len(dbt_keys.candidates(manifest, False, dataset)) == 4

    parsed = dbt.extract(manifest, errs, warns, True, dataset)
    assert parsed[0][1]["unique_keys"] == [["firm", "yr"]]
    assert parsed[0][1]["foreign_keys"] == [
        {"fields": ["firm", "yr"], "reference": {"resource": "main.companies", "fields": ["id", "year"]}},
        {"fields": ["code"], "reference": {"resource": "main.companies", "fields": ["code"]}},
    ]
    assert parsed[1][1]["unique_keys"] == [["code"]]

    relation = manifest["nodes"]["model.ex.parent"]["relation_name"]
    manifest["nodes"]["model.ex.child"]["constraints"][1]["to"] = relation
    manifest["nodes"]["model.ex.child"]["columns"]["code"]["constraints"][0]["to"] = relation
    assert parsed == dbt.extract(manifest, errs, warns, True, dataset)
    assert errs == [] and warns == []


def test_dbt_keys_explicit_meta_and_conflicts() -> None:
    manifest, dataset = _dbt_keys_fixture()
    manifest["nodes"]["model.ex.child"]["config"]["meta"] = {"unique_keys": [["yr", "firm"]]}
    manifest["nodes"]["model.ex.parent"]["meta"] = {"unique_keys": [["year"]]}
    errs: list[str] = []
    off = dbt.extract(manifest, errs, [], False, dataset)
    assert off[0][1]["unique_keys"] == [["yr", "firm"]]
    assert off[1][1]["unique_keys"] == [["year"]]
    assert errs == []

    dbt.extract(manifest, errs, [], True, dataset)
    assert len(errs) == 1
    assert "config.meta.unique_keys[0]" in errs[0] and "constraints[0]" in errs[0]


def test_dbt_keys_ambiguous_and_unresolved_targets() -> None:
    manifest, dataset = _dbt_keys_fixture()
    nodes = manifest["nodes"]
    other = copy.deepcopy(nodes["model.ex.parent"])
    other["package_name"] = "another"
    other["alias"] = "other"
    other["relation_name"] = '"other"."main"."companies"'
    nodes["model.another.parent"] = other
    nodes["model.ex.parent"]["version"] = 2
    nodes["model.ex.child"]["depends_on"]["nodes"] = ["model.another.parent", "model.ex.parent"]

    catalog = dbt_keys.Catalog(nodes, dataset)
    with pytest.raises(dbt_keys._Skip, match="ambiguous target"):
        catalog._target(nodes["model.ex.child"], "ref('parent')")
    assert catalog._target(nodes["model.ex.child"], "ref('ex', 'parent', version=2)")["name"] == "main.companies"
    with pytest.raises(dbt_keys._Skip):
        catalog._target(nodes["model.ex.child"], "ref('ex', 'parent', v=1)")
    with pytest.raises(dbt_keys._Skip, match="model is not in the dataset"):
        catalog._target(nodes["model.ex.child"], "ref('another', 'parent')")
    with pytest.raises(dbt_keys._Skip):
        catalog._target(nodes["model.ex.child"], "source('ex','parent')")
    with pytest.raises(dbt_keys._Skip):
        catalog._target(nodes["model.ex.child"], '"third"."main"."companies"')

    warns: list[str] = []
    tables = dbt.extract(manifest, [], warns, True, dataset)
    assert len(warns) == 3
    assert sum("ambiguous target" in w for w in warns) == 2
    assert any("model is not in the dataset" in w for w in warns)
    assert all("foreign_keys" not in v for _, v in tables)


def test_dbt_keys_bad_pair_counts_and_other_databases() -> None:
    manifest, dataset = _dbt_keys_fixture()
    manifest["nodes"]["model.ex.child"]["constraints"][1]["to_columns"] = ["id"]
    warns: list[str] = []
    dbt.extract(manifest, [], warns, True, dataset)
    assert len(warns) == 1 and "count mismatch" in warns[0]

    manifest["nodes"]["model.ex.child"]["database"] = "a"
    manifest["nodes"]["model.ex.parent"]["database"] = "b"
    warns.clear()
    dbt.extract(manifest, [], warns, True, dataset)
    assert len(warns) == 2 and all("another database" in w for w in warns)


def test_dbt_keys_tests_only_offer_unconditional_undeclared_keys() -> None:
    manifest, dataset = _dbt_keys_fixture()
    nodes = manifest["nodes"]
    base_test = {
        "resource_type": "test",
        "attached_node": "model.ex.child",
        "depends_on": {"nodes": ["model.ex.parent", "model.ex.child"]},
        "column_name": "code",
        "test_metadata": {
            "name": "relationships",
            "kwargs": {"column_name": "code", "field": "code", "to": "ref('parent')"},
        },
    }
    nodes["test.rel"] = copy.deepcopy(base_test)
    uniq_test = copy.deepcopy(base_test)
    uniq_test["test_metadata"] = {"name": "unique", "kwargs": {"column_name": "code"}}
    uniq_test["depends_on"]["nodes"] = ["model.ex.child"]
    nodes["test.uniq"] = copy.deepcopy(uniq_test)

    for tid, cfg in (
        ("where", {"where": "condition"}),
        ("warn", {"severity": "WARN"}),
        ("disabled", {"enabled": False}),
        ("limit", {"limit": 5}),
        ("custom", {"error_if": "> 2"}),
    ):
        t = copy.deepcopy(uniq_test)
        t["config"] = cfg
        nodes[f"test.{tid}"] = t

    expr_test = copy.deepcopy(uniq_test)
    expr_test["config"] = {}
    expr_test["column_name"] = None
    nodes["test.expression"] = expr_test

    lines = dbt_keys.candidates(manifest, True, dataset)
    assert sum(l.startswith("skipped") for l in lines) == 6
    assert len(lines) == 8
    assert "target needs" in lines[0] and "main.companies" in lines[0]
    assert "unique_keys" in lines[1]

    dataset["resources"][0]["schema"]["primaryKey"] = ["code"]
    dataset["resources"][1]["schema"]["uniqueKeys"] = [["code"]]
    lines = dbt_keys.candidates(manifest, True, dataset)
    assert len(lines) == 7
    assert "target needs" not in lines[0]

    dataset["resources"][0]["schema"]["foreignKeys"] = [
        {"fields": ["code"], "reference": {"fields": ["code"], "resource": "main.companies"}}
    ]
    assert all(l.startswith("skipped") for l in dbt_keys.candidates(manifest, True, dataset))


# ---------------------------------------------------------------------------
# descriptions/documents.py tests
# ---------------------------------------------------------------------------


def test_documents_links_and_placement(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    (root / "docs").mkdir()
    (root / "docs/g.md").write_text("[ok](../a.md) [folder](../docs) [missing](bad.png)", encoding="utf-8")
    (root / "a.md").write_text("[cycle](docs/g.md)", encoding="utf-8")

    report = Report()
    docs = Documents()
    docs.list("main.t", {"documents": ["docs/g.md"]}, "t", report)
    docs.list("", {"documents": ["docs/g.md"]}, "d", report)
    found = docs.check(root, [], report)
    assert report.errors == []
    assert len(report.warnings) == 1
    assert [(d.path, ",".join(d.about)) for d in found] == [
        (Path("a.md"), ""),
        (Path("docs/g.md"), "main.t,"),
    ]

    (root / "a.md").write_text("![img](.env) <img src='../out'>", encoding="utf-8")
    (root / "docs/a.md").write_text("", encoding="utf-8")
    docs = Documents()
    docs.list(
        "main.t",
        {
            "documents": ["a.md", "docs/a.md", "missing", ".env", "README.md", "docs/README.md"],
            "image": "../a",
        },
        "t",
        report,
    )
    docs.check(root, [], report)
    for msg in ("hidden path", "duplicate guide", "missing document", "hidden link", "../out"):
        assert any(msg in e for e in report.errors), f"missing {msg!r} in {report.errors}"


def test_documents_translations_beside_guides(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    (root / "docs").mkdir()
    for name, text in (
        ("README.md", "Guide"),
        ("README.ja.md", "[図](docs/fig.png)"),
        ("README.zh-Hant.md", ""),
        ("README.draft.md", ""),
        ("README.x.md", ""),
        ("README.old.md", ""),
        ("docs/t.fdl.tmp.md", ""),
        ("docs/fig.png", ""),
        ("docs/t.fdl.md", ""),
        ("docs/t.fdl.ja.md", "本文"),
        ("docs/t.fdl.en.md", "---\ntable: main.t\n---"),
        ("docs/u.ja.md", ""),
    ):
        (root / name).write_text(text, encoding="utf-8")

    report = Report()
    docs = Documents()
    docs.guide("", Path("README.md"), None, "README.md", report)
    docs.guide("main.t", Path("docs/t.fdl.md"), "Body", "docs/t.fdl.md", report)
    docs.list("main", {"documents": ["README.zh-Hant.md"]}, "d", report)
    found = docs.check(root, [], report)

    assert all(not d.about for d in found if d.translation is not None)
    assert [(d.path, d.role, d.translation) for d in found] == [
        (Path("README.ja.md"), None, (Path("README.md"), "ja")),
        (Path("README.md"), "guide", None),
        (Path("README.zh-Hant.md"), None, (Path("README.md"), "zh-Hant")),
        (Path("docs/fig.png"), None, None),
        (Path("docs/t.fdl.en.md"), None, (Path("docs/t.fdl.md"), "en")),
        (Path("docs/t.fdl.ja.md"), None, (Path("docs/t.fdl.md"), "ja")),
        (Path("docs/t.fdl.md"), "guide", None),
    ]
    assert len(report.errors) == 1
    assert "t.fdl.en.md" in report.errors[0]


@pytest.mark.skipif(sys.platform == "win32", reason="unix symlinks")
def test_documents_unlisted_files_git_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    root = tmp_path.resolve()

    def _git(cwd: Path, *args: str) -> None:
        res = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=cwd,
            capture_output=True,
            check=False,
        )
        assert res.returncode == 0, res.stderr.decode()

    _git(root, "init", "-q")
    for d in ("real", "sub", "hidden"):
        (root / d).mkdir()
    for name, text in (
        (".gitignore", "secret.txt\nlisted.txt\nmemo.md\nhidden\na.ja.md\n"),
        ("a.ja.md", "[1](ja.png)"),
        ("ja.png", ""),
        ("memo.md", "[draft](draft.png)"),
        ("draft.png", ""),
        ("sub/s.txt", ""),
        ("sub/secret.md", ""),
        ("sub/.gitignore", "secret.md"),
        ("hidden/h.txt", ""),
        ("secret.txt", ""),
        ("listed.txt", ""),
        ("real/x.txt", ""),
        ("real/secret.txt", ""),
        ("z.txt", ""),
        (
            "a.md",
            "[1](secret.txt) [2](alias.txt) [3](link/x.txt) [4](link/secret.txt) "
            "[5](z.txt) [6](memo.md) [7](sub/s.txt) [8](sub/secret.md) [9](hidden/h.txt)",
        ),
    ):
        (root / name).write_text(text, encoding="utf-8")

    os.symlink("secret.txt", root / "alias.txt")
    os.symlink("real", root / "link")
    for d in ("sub", "hidden"):
        _git(root / d, "init", "-q")
        _git(root / d, "commit", "-q", "--allow-empty", "-m", "x")
    _git(root, "add", "sub")

    def _find(rep: Report) -> list[Document]:
        docs = Documents()
        docs.list("", {"documents": ["a.md", "listed.txt"]}, "d", rep)
        docs.guide("", Path("a.md"), None, "a.md", rep)
        return docs.check(root, [], rep)

    report = Report()
    found = _find(report)
    assert report.errors == [], report.errors
    assert [str(d.path) for d in found] == ["a.md", "link/x.txt", "listed.txt", "sub/s.txt", "z.txt"]
    assert found[0].links == {Path("link/x.txt"), Path("sub/s.txt"), Path("z.txt")}
    assert len(report.warnings) == 8

    # Broken git config prevents commit.
    (root / ".git/config").write_text("[", encoding="utf-8")
    _find(report)
    assert any("Git ignores" in e for e in report.errors)


# ---------------------------------------------------------------------------
# descriptions/__init__.py tests
# ---------------------------------------------------------------------------


def test_explicit_visibility_takes_precedence() -> None:
    undescribed = {"materialized": "table", "source_path": "t.sql"}
    visible = {"hidden": False}
    private = {"hidden": True}
    for hide_undescribed, schema, table, guide, expected in (
        (False, None, undescribed, False, False),
        (True, None, undescribed, False, True),
        (True, None, undescribed, True, False),
        (True, None, {**undescribed, "columns": [{"name": "date"}]}, False, True),
        (True, None, {"columns": [{"name": "date", "description": "Day"}]}, False, False),
        (True, None, {"hidden": False}, False, False),
        (True, None, {"title": {"en": "T"}}, False, False),
        (True, private, visible, False, True),
        (True, visible, undescribed, False, False),
        (True, visible, private, False, True),
    ):
        assert hidden(hide_undescribed, schema, table, guide) is expected


def test_unlicensed_visible_table_is_named() -> None:
    lic = [{"id": "CC0-1.0"}]

    def _tbl(licensed: bool, is_hidden: bool) -> dict[str, Any]:
        t: dict[str, Any] = {"hidden": is_hidden}
        if licensed:
            t["licenses"] = copy.deepcopy(lic)
        return t

    def _unlicensed(dataset: dict[str, Any], a: dict[str, Any], b: dict[str, Any]) -> str | None:
        checked = Checked(
            suggestions=[],
            dataset=dataset,
            schemas={},
            tables={},
            table_descriptions={"main.a": a, "main.b": b},
            guides=set(),
            documents=[],
            missing=[],
        )
        return checked._unlicensed()

    none = _tbl(False, False)
    assert (_unlicensed({}, none, none) or "").endswith("the dataset has no license")
    assert (_unlicensed({"licenses": []}, _tbl(True, False), none) or "").endswith(
        "no license for main.b"
    )
    assert _unlicensed({}, _tbl(True, False), _tbl(False, True)) is None
    assert _unlicensed({"licenses": lic}, none, none) is None


def test_discovers_by_suffix_and_target_only(tmp_path: Path) -> None:
    p = _fixture(tmp_path)
    for folder in (".venv", ".git", ".hidden", "target", "node_modules", "dbt_packages", "tables"):
        d = p.root / "nested" / folder
        d.mkdir(parents=True)
        (d / "x.fdl.yml").write_text("garbage", encoding="utf-8")
    (p.root / "nested/a.fdl.md").write_text("---\r\ntable: main.t\r\n---\r\nGuide", encoding="utf-8")
    (p.root / "b.fdl.yml").write_text("schema: main\ntitle: Example", encoding="utf-8")

    checked = read(p, None)
    assert "main.t" in checked.guides
    assert checked.schemas["main"]["title"]["und"] == "Example"

    for bad in ("---\ntable: main.t", "no front matter"):
        with pytest.raises(FdlError):
            parse(bad, True)
    with pytest.raises(FdlError):
        parse("title: x\ntitle: y", False)


@pytest.mark.skipif(sys.platform == "win32", reason="unix symlinks")
def test_follows_linked_folders_and_guides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    top = tmp_path.resolve()
    root = top / "sets/a"
    (root / "own").mkdir(parents=True)
    (top / "models/mart").mkdir(parents=True)
    p = _fixture(root)
    os.symlink("../../models", root / "models")
    subprocess.run(["git", "init", "-q"], cwd=top, check=True)

    (top / "models/mart/t.fdl.yml").write_text("table: main.t", encoding="utf-8")
    (top / "one.fdl.yml").write_text("schema: main", encoding="utf-8")
    (top / "sets/other.fdl.yml").write_text("garbage", encoding="utf-8")
    (root / "own/x.fdl.yml").write_text("schema: main", encoding="utf-8")
    for target, link in (
        ("../../models/mart", "again"),
        ("../../../models", "own/models"),
        ("../../sets/a", "../../models/back"),
        ("own", "alias"),
        ("../../one.fdl.yml", "one.fdl.yml"),
        ("..", "sets"),
        ("missing", "broken"),
    ):
        os.symlink(target, root / link)

    files = description_files(root)
    assert files == [Path("again/t.fdl.yml"), Path("one.fdl.yml"), Path("own/x.fdl.yml")]

    (root / "dbt_project.yml").write_text("", encoding="utf-8")
    assert ".dbtignore" in _errors(p)

    (root / "dbt_project.yml").write_text("model-paths: [unused]", encoding="utf-8")
    read(p, None)
    (root / "real").mkdir()
    (root / "again").unlink()
    (root / "models").unlink()
    (root / "own/models").unlink()
    os.symlink("../../../models", root / "real/shared")
    (root / "dbt_project.yml").write_text("model-paths: [real]", encoding="utf-8")
    assert ".dbtignore" in _errors(p)


def test_manifest_has_only_what_source_gives(tmp_path: Path) -> None:
    p = _fixture(tmp_path)
    manifest = read(p, None).manifest()
    source = p.source()
    assert set(manifest.keys()) == set(source.keys())


def test_register_and_relations_validation(tmp_path: Path) -> None:
    p = _fixture(tmp_path)
    (p.root / "t.fdl.yml").write_text(
        "table: main.t\ncolumns: [{name: id, entity: a.item}]",
        encoding="utf-8",
    )

    def _write_reg(reg: dict[str, Any]) -> None:
        src = p.source()
        src["entities"] = [{"name": "a.item", "title": "Item", "register": reg}]
        p.write_source(src)

    _write_reg({"table": "main.t", "column": "id", "label": "file"})
    entity = read(p, None).dataset["entities"][0]
    assert entity["title"] == {"und": "Item"}
    _write_reg({"table": "main.t", "column": "ID", "label": "File"})
    assert read(p, None).dataset["entities"][0] == entity

    for reg, err_fragment in (
        ({"table": "main.x", "column": "id"}, "/table: unknown table main.x"),
        ({"table": "main.t", "column": "id", "label": "x"}, "/label: unknown column main.t.x"),
        (
            {"table": "main.t", "column": "file"},
            "/column: column main.t.file does not have the identifiers of a.item",
        ),
    ):
        _write_reg(reg)
        assert f"entities/0/register{err_fragment}" in _errors(p)

    # Clear entities and test relations.
    src = p.source()
    src.pop("entities", None)
    p.write_source(src)
    path = p.root / "t.fdl.yml"
    cols = "table: main.t\ncolumns: [{name: id, entity: a}, {name: file, entity: b}]\n"
    path.write_text(
        f"{cols}relations: [{{subject: ID, property: owner, object: File}}]",
        encoding="utf-8",
    )
    assert read(p, None).table_descriptions["main.t"]["relations"] == [
        {"subject": "id", "property": "owner", "object": "file"}
    ]

    path.write_text(
        f"{cols}relations: ["
        "{subject: id, property: owner, object: oops}, "
        "{subject: id, property: owner, object: id}, "
        "{subject: id, property: owner, object: id}]",
        encoding="utf-8",
    )
    err = _errors(p)
    assert "t.fdl.yml/relations/0/object: unknown column main.t.oops" in err
    assert "t.fdl.yml/relations/1: subject and object are the same column" in err
    assert "t.fdl.yml/relations/2: duplicate relation (also /relations/1)" in err


def test_merges_disjoint_keys_and_reports_all_conflicts(tmp_path: Path) -> None:
    p = _fixture(tmp_path)
    doc = p.source()
    doc["resources"][0]["schema"]["fields"][0]["title"] = "Code"
    p.write_settings({"dbt": {"manifest": "manifest.json"}})
    p.write_source(doc)
    path = p.root / "t.fdl.yml"
    path.write_text("table: main.t\ncolumns: [{name: ID, description: Key}]", encoding="utf-8")
    assert "manifest.json" in _errors(p)

    dbt_manifest = {
        "nodes": {
            "model.p.t": {
                "resource_type": "model",
                "schema": "main",
                "alias": "t",
                "config": {"materialized": "table"},
                "columns": {"ID": {"name": "ID", "config": {"meta": {"title": "Column"}}}},
            }
        }
    }
    (p.root / "manifest.json").write_text(json.dumps(dbt_manifest), encoding="utf-8")
    path.write_text("table: main.t\ncolumns: [{name: id, title: Identifier}]", encoding="utf-8")
    (p.root / "z.fdl.yml").write_text("table: main.t\nsources: [missing]", encoding="utf-8")
    err = _errors(p)
    for token in (
        "manifest.json#nodes.model.p.t",
        "datapackage.json/resources/0",
        "t.fdl.yml",
        "z.fdl.yml/sources/0",
    ):
        assert token in err, err

    p.write_settings({})
    doc["sources"] = [{"id": "missing", "title": "Resolved"}]
    p.write_source(doc)
    path.write_text(
        "table: main.t\ncolumns: [{name: ID, description: Key}]\nsources: [missing]",
        encoding="utf-8",
    )
    (p.root / "z.fdl.yml").write_text("table: main.t\nlicenses: [custom]", encoding="utf-8")
    checked = read(p, None)
    assert checked.table_descriptions["main.t"]["sources"][0]["title"] == "Resolved"
    col = checked.table_descriptions["main.t"]["columns"][0]
    assert col["title"]["und"] == "Code"
    assert col["description"]["und"] == "Key"


def test_load_meta_only_synthesizes_stub_resources(tmp_path: Path) -> None:
    p = Project(tmp_path)
    p.write_source({"name": "meta_test", "resources": []})
    (tmp_path / "t.fdl.yml").write_text(
        "table: main.sales\ntitle: Sales\nprimary_key: [id]\ncolumns:\n  - name: id\n    description: ID\n",
        encoding="utf-8",
    )
    checked = load_meta_only(p)
    m = checked.manifest()
    assert len(m["resources"]) == 1
    res = m["resources"][0]
    assert res["name"] == "main.sales"
    assert res["title"] == "Sales"
    assert res["schema"]["primaryKey"] == ["id"]
    assert res["schema"]["fields"][0]["description"] == "ID"


# ---------------------------------------------------------------------------
# fdl/documents.py tests
# ---------------------------------------------------------------------------


def test_documents_store_and_mediatype(tmp_path: Path) -> None:
    assert doc_store.mediatype(Path("README.md")) == "text/markdown"
    assert doc_store.mediatype(Path("img.PNG")) == "image/png"
    assert doc_store.mediatype(Path("map.pmtiles")) == "application/vnd.pmtiles"
    assert doc_store.mediatype(Path("data.unknown")) is None

    p = Project(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/img.png").write_bytes(b"pngbytes")
    docs = [
        Document(
            path=Path("docs/guide.fdl.md"),
            about=["main.t"],
            role="guide",
            links={Path("docs/img.png")},
            body="# Guide\n",
        ),
        Document(
            path=Path("docs/guide.fdl.ja.md"),
            body="# ガイド\n",
            translation=(Path("docs/guide.fdl.md"), "ja"),
        ),
        Document(path=Path("docs/img.png")),
    ]
    resources = doc_store.store(p, docs)
    assert [r["name"] for r in resources] == [
        "docs/guide.fdl.ja.md",
        "docs/guide.fdl.md",
        "docs/img.png",
    ]
    guide_res = resources[1]
    expected_hash = sha256_bytes(b"# Guide\n")
    assert guide_res["path"] == f"assets/{expected_hash}"
    assert guide_res["hash"] == f"sha256:{expected_hash}"
    assert guide_res["mediatype"] == "text/markdown"
    assert guide_res["fdl:role"] == "guide"
    assert guide_res["fdl:about"] == ["main.t"]
    assert guide_res["fdl:links"] == ["docs/img.png"]
    assert doc_store.local(p, guide_res["path"]).read_bytes() == b"# Guide\n"

    ja_res = resources[0]
    assert ja_res["fdl:translationOf"] == "docs/guide.fdl.md"
    assert ja_res["fdl:language"] == "ja"


# ---------------------------------------------------------------------------
# fdl/assets.py tests
# ---------------------------------------------------------------------------


class _DummySource:
    def __init__(self, db: duckdb.DuckDBPyConnection, tables: dict[str, list[DataFile]]) -> None:
        self.db = db
        self.tables = tables

    def relation(self, resource: dict[str, Any]) -> str:
        return resource["name"].split(".", 1)[-1]


class _DummySources:
    def __init__(self, db: duckdb.DuckDBPyConnection, tables: dict[str, list[DataFile]]) -> None:
        self.tables = tables
        self._source = _DummySource(db, tables)

    def can_read(self, resource: dict[str, Any]) -> bool:
        return True

    def of(self, resource: dict[str, Any]) -> _DummySource:
        return self._source


def test_assets_local_and_attach(tmp_path: Path) -> None:
    p = Project(tmp_path)
    img_bytes = b"hello-image"
    digest = sha256_bytes(img_bytes)
    assets_dir = tmp_path / "data/assets"
    assets_dir.mkdir(parents=True)
    img_file = assets_dir / f"{digest}.png"
    img_file.write_bytes(img_bytes)
    (assets_dir / "not-a-hash.png").write_bytes(b"ignore")

    found_local = assets_mod.local(p)
    assert found_local == {f"assets/{digest}": img_file}

    db = duckdb.connect(":memory:")
    db.execute(f"CREATE TABLE t AS SELECT '{digest}' AS photo, 1 AS id")
    tables = {"main.t": [DataFile(file=StoredFile(path="t.parquet", bytes=10), rows=1)]}
    sources = _DummySources(db, tables)

    resources: list[dict[str, Any]] = [
        {
            "name": "main.t",
            "type": "table",
            "schema": {
                "fields": [
                    {"name": "photo", "type": "string", "fdl:asset": True},
                    {"name": "id", "type": "integer"},
                ]
            },
        }
    ]
    assets_mod.attach(p, resources, [], None, sources)
    assert len(resources) == 2
    asset = resources[1]
    assert asset["path"] == f"assets/{digest}"
    assert asset["hash"] == f"sha256:{digest}"
    assert asset["bytes"] == len(img_bytes)
    assert asset["mediatype"] == "image/png"
    assert asset["fdl:role"] == "asset"
    assert asset["fdl:about"] == ["main.t"]

    # Reuse from previous snapshot even when local file is deleted.
    img_file.unlink()
    snap = Snapshot(descriptor={"resources": copy.deepcopy(resources)}, tables=copy.deepcopy(tables))
    resources2 = [copy.deepcopy(resources[0])]
    assets_mod.attach(p, resources2, [snap], None, sources)
    assert len(resources2) == 2
    assert resources2[1]["path"] == f"assets/{digest}"

    # Missing file without previous snapshot raises FdlError.
    resources3 = [copy.deepcopy(resources[0])]
    with pytest.raises(FdlError, match="neither in data/assets nor in the previous commit"):
        assets_mod.attach(p, resources3, [], None, sources)

    # Checksum mismatch raises FdlError.
    img_file.write_bytes(b"corrupted")
    resources4 = [copy.deepcopy(resources[0])]
    with pytest.raises(FdlError, match="the SHA-256 of"):
        assets_mod.attach(p, resources4, [], None, sources)
