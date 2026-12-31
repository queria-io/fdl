"""The published JSON Schemas accept what the command writes and reject what it refuses."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from fdl.descriptions.rules import _build_format_checker

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "src" / "fdl" / "schemas" / "v2"

DATASET = (SCHEMA_DIR / "dataset.json").read_text(encoding="utf-8")
SCHEMA = (SCHEMA_DIR / "schema.json").read_text(encoding="utf-8")
TABLE = (SCHEMA_DIR / "table.json").read_text(encoding="utf-8")
CATALOG = (SCHEMA_DIR / "catalog.json").read_text(encoding="utf-8")
MANIFEST = (SCHEMA_DIR / "manifest.json").read_text(encoding="utf-8")
LOCK = (SCHEMA_DIR / "lock.json").read_text(encoding="utf-8")

_FORMAT_CHECKER = _build_format_checker()


def compile_schema(raw: str) -> Draft202012Validator:
    target = json.loads(raw)
    registry = Registry()
    for bundled in (DATASET, SCHEMA, TABLE, CATALOG, MANIFEST, LOCK):
        doc = json.loads(bundled)
        if doc["$id"] != target["$id"]:
            registry = registry.with_resource(doc["$id"], Resource.from_contents(doc))
    return Draft202012Validator(
        target,
        registry=registry,
        format_checker=_FORMAT_CHECKER,
    )


def sample_manifest() -> dict[str, Any]:
    sha = "a" * 64
    return {
        "$schema": "https://fdl.queria.io/schemas/v2/manifest.json",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "title": "Shop",
        "description": "Orders and sales",
        "keywords": ["retail"],
        "languages": ["en", "ja"],
        "created": "2026-12-26T01:19:50Z",
        "licenses": [
            {
                "name": "CC-BY-4.0",
                "path": "https://creativecommons.org/licenses/by/4.0/",
                "fdl:commercialUse": True,
            }
        ],
        "fdl:translations": {"ja": {"title": "店舗", "keywords": ["小売"]}},
        "fdl:commit": "019b57a2-0000-7000-8000-000000000002",
        "resources": [
            {
                "name": "main.sales",
                "type": "table",
                "format": "parquet",
                "mediatype": "application/vnd.apache.parquet",
                "title": "Sales",
                "fdl:keywords": ["revenue"],
                "schema": {
                    "fields": [
                        {"name": "id", "type": "integer", "fdl:id": 1, "fdl:type": "long"},
                        {"name": "sold_at", "type": "date", "fdl:id": 2, "fdl:type": "date"},
                    ],
                    "primaryKey": ["id"],
                },
            },
            {
                "name": "main.audited",
                "type": "table",
                "format": "parquet",
                "schema": {
                    "fields": [{"name": "id", "type": "integer", "fdl:id": 1, "fdl:type": "long"}]
                },
            },
            {
                "name": "README.md",
                "path": f"assets/{sha}",
                "bytes": 42,
                "hash": f"sha256:{sha}",
                "mediatype": "text/markdown",
                "fdl:about": [""],
                "fdl:role": "guide",
            },
        ],
    }


def test_all_v2_schemas_compile_and_validate_examples() -> None:
    dataset = compile_schema(DATASET)
    schema = compile_schema(SCHEMA)
    table = compile_schema(TABLE)
    catalog = compile_schema(CATALOG)
    manifest = compile_schema(MANIFEST)
    lock = compile_schema(LOCK)

    valid_dataset = {
        "$schema": "https://fdl.queria.io/schemas/v2/dataset.json",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "language": "en",
        "title": {"en": "Shop", "ja": "店舗"},
        "keywords": ["retail"],
        "licenses": ["CC-BY-4.0"],
        "fdl:dependencies": {
            "places": {"url": "https://data.example.org/places/", "version": "^2.0.0"}
        },
        "fdl:definitions": {
            "acme": {"url": "https://data.example.org/acme/", "version": "^1.0.0"}
        },
        "myorg:owner": "data-team",
    }
    assert dataset.is_valid(valid_dataset), list(dataset.iter_errors(valid_dataset))
    assert not dataset.is_valid({"name": "shop", "fdl:typo": True})
    assert not dataset.is_valid({"name": "shop", "unknown_field": 1})

    valid_schema = {
        "$schema": "https://fdl.queria.io/schemas/v2/schema.json",
        "schema": "main",
        "title": "Store records",
        "myorg:tier": "gold",
    }
    assert schema.is_valid(valid_schema)
    assert not schema.is_valid({"schema": "main", "fdl:hidden": True})

    valid_table = {
        "$schema": "https://fdl.queria.io/schemas/v2/table.json",
        "table": "main.sales",
        "title": "Sales",
        "primary_key": ["id"],
        "unique_keys": [["store_id", "sale_number"]],
        "foreign_keys": [
            {
                "fields": ["store_id"],
                "reference": {"resource": "main.stores", "fields": ["id"]},
            }
        ],
        "columns": [{"name": "amount", "description": "Total price", "myorg:pii": False}],
    }
    assert table.is_valid(valid_table), list(table.iter_errors(valid_table))
    assert not table.is_valid({"table": "sales"})

    sha = "a" * 64
    valid_catalog = {
        "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
        "profile": "data-package-catalog",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "fdl:futureArchive": "archive/2026.json",
        "resources": [
            {
                "name": "1.0.0",
                "profile": "data-package",
                "format": "json",
                "mediatype": "application/json",
                "path": "commits/019b57a1-0000-7000-8000-000000000001.json",
                "hash": f"sha256:{sha}",
                "created": "2026-12-25T01:19:50Z",
                "fdl:version": "1.0.0",
                "fdl:commit": "019b57a1-0000-7000-8000-000000000001",
                "fdl:published": "2026-12-25T01:20:00Z",
            },
            {
                "name": "2.0.0",
                "profile": "data-package",
                "format": "json",
                "mediatype": "application/json",
                "path": "datapackage-019b57a2-0000-7000-8000-000000000002.json",
                "hash": f"sha256:{sha}",
                "created": "2026-12-26T01:19:50Z",
                "fdl:version": "2.0.0",
                "fdl:commit": "019b57a2-0000-7000-8000-000000000002",
                "fdl:catalog": "catalog/019b57a2-0000-7000-8000-000000000002/",
                "fdl:published": "2026-12-26T01:20:00Z",
            },
        ],
    }
    assert catalog.is_valid(valid_catalog), list(catalog.iter_errors(valid_catalog))
    assert not catalog.is_valid(
        {
            "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
            "id": "019a3c4e-7b2a-7000-8000-000000000001",
            "name": "shop",
            "resources": [],
        }
    )

    valid_manifest = sample_manifest()
    assert manifest.is_valid(valid_manifest), list(manifest.iter_errors(valid_manifest))

    # A table may name the files that can be read directly.
    manifest_with_table_path = copy.deepcopy(valid_manifest)
    manifest_with_table_path["resources"][0]["path"] = ["tables/main.sales/a.parquet"]
    assert manifest.is_valid(manifest_with_table_path)

    bad_manifest = copy.deepcopy(valid_manifest)
    bad_manifest["resources"][0]["name"] = "sales"
    assert not manifest.is_valid(bad_manifest)

    valid_lock = {
        "$schema": "https://fdl.queria.io/schemas/v2/lock.json",
        "lockfileVersion": 1,
        "dependencies": {
            "places": {
                "url": "https://data.example.org/places/",
                "requested": "^2.0.0",
                "id": "0199a000-0000-7000-8000-000000000001",
                "version": "2.1.3",
                "commit": "019b57a1-0000-7000-8000-000000000001",
                "path": "datapackage-019b57a1-0000-7000-8000-000000000001.json",
                "hash": f"sha256:{sha}",
                "catalog": "https://data.example.org/places/rest/019b57a1-0000-7000-8000-000000000001",
            },
            "dp_only": {
                "url": "https://data.example.org/dp/",
                "requested": "^1.0.0",
                "id": "0199a000-0000-7000-8000-000000000002",
                "version": "1.0.0",
                "commit": "019b57a1-0000-7000-8000-000000000002",
                "path": "datapackage-019b57a1-0000-7000-8000-000000000002.json",
                "hash": f"sha256:{sha}",
            },
        },
        "definitions": {
            "acme": {
                "url": "https://data.example.org/acme/",
                "requested": "^1.0.0",
                "id": "0198a000-0000-7000-8000-000000000001",
                "version": "1.0.0",
                "commit": "019a0000-0000-7000-8000-000000000001",
                "path": "datapackage-019a0000-0000-7000-8000-000000000001.json",
                "hash": f"sha256:{sha}",
                "entities": ["acme.customer"],
            }
        },
    }
    assert lock.is_valid(valid_lock), list(lock.iter_errors(valid_lock))
    assert not lock.is_valid({"lockfileVersion": 2})


def test_source_schemas_accept_legacy_aliases_and_reject_duplicates() -> None:
    dataset = compile_schema(DATASET)
    schema = compile_schema(SCHEMA)
    table = compile_schema(TABLE)
    uid = "019a3c4e-7b2a-7000-8000-000000000001"

    # dataset.json: canonical id/keywords and legacy fdl:id/topics are accepted individually.
    assert dataset.is_valid({"name": "shop", "id": uid, "keywords": ["retail"]})
    assert dataset.is_valid({"name": "shop", "fdl:id": uid, "topics": ["retail"]})
    # dataset.json: specifying both id and fdl:id is rejected.
    assert not dataset.is_valid({"name": "shop", "id": uid, "fdl:id": uid})
    # dataset.json: specifying both keywords and topics is rejected.
    assert not dataset.is_valid({"name": "shop", "keywords": ["retail"], "topics": ["retail"]})

    # schema.json: canonical keywords and legacy topics accepted, combined rejected.
    assert schema.is_valid({"schema": "main", "keywords": ["sales"]})
    assert schema.is_valid({"schema": "main", "topics": ["sales"]})
    assert not schema.is_valid({"schema": "main", "keywords": ["sales"], "topics": ["sales"]})

    # table.json: canonical keywords and legacy topics accepted on table and column, duplicates rejected.
    assert table.is_valid(
        {
            "table": "main.sales",
            "keywords": ["sales"],
            "columns": [{"name": "amount", "keywords": ["money"]}],
        }
    )
    assert table.is_valid(
        {
            "table": "main.sales",
            "topics": ["sales"],
            "columns": [{"name": "amount", "topics": ["money"]}],
        }
    )
    assert not table.is_valid(
        {"table": "main.sales", "keywords": ["sales"], "topics": ["sales"]}
    )
    assert not table.is_valid(
        {
            "table": "main.sales",
            "columns": [{"name": "amount", "keywords": ["money"], "topics": ["money"]}],
        }
    )


def test_manifest_allows_unknown_properties_inside_nested_objects() -> None:
    # Compile manifest.json standalone (without loading source schemas) to ensure it is self-contained.
    doc = json.loads(MANIFEST)
    manifest = Draft202012Validator(doc, registry=Registry(), format_checker=_FORMAT_CHECKER)

    m = sample_manifest()
    m["fdl:futureRoot"] = "ok"
    m["fdl:temporalCoverage"] = {
        "start": "2020-04",
        "end": None,
        "fdl:calendar": "gregorian",
    }
    m["fdl:annotations"] = {"viewer": {"theme": "compact", "extra": 1}}
    m["resources"][0]["fdl:temporalCoverage"] = {
        "start": "2024",
        "fdl:precision": "year",
    }
    m["resources"][0]["fdl:relations"] = [
        {
            "subject": "id",
            "property": "parentOrganization",
            "object": "id",
            "fdl:confidence": 0.99,
        }
    ]
    m["resources"][0]["fdl:metrics"] = [
        {
            "name": "total_sales",
            "agg": "sum",
            "expr": "amount",
            "fdl:unit": "JPY",
        }
    ]
    assert manifest.is_valid(m), list(manifest.iter_errors(m))

    # Forbidden source-only keys and malformed nested objects are still rejected.
    bad_root = sample_manifest()
    bad_root["fdl:dbt"] = {"manifest": "target/manifest.json"}
    assert not manifest.is_valid(bad_root)

    bad_relation = sample_manifest()
    bad_relation["resources"][0]["fdl:relations"] = [
        {"subject": "id", "property": "parentOrganization"}
    ]
    assert not manifest.is_valid(bad_relation)


def test_catalog_accepts_legacy_withdrawn_entries_without_hash_created_or_published() -> None:
    catalog = compile_schema(CATALOG)

    with_withdrawn = {
        "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
        "profile": "data-package-catalog",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "resources": [
            {
                "name": "1.0.0",
                "profile": "data-package",
                "format": "json",
                "path": "commits/019b57a1-0000-7000-8000-000000000001.json",
                "fdl:version": "1.0.0",
                "fdl:commit": "019b57a1-0000-7000-8000-000000000001",
                "fdl:withdrawn": "Removed mistakenly published personal data",
            }
        ],
    }
    assert catalog.is_valid(with_withdrawn), list(catalog.iter_errors(with_withdrawn))

    # Non-withdrawn entry without hash/created/fdl:published must still fail.
    missing_required = {
        "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
        "profile": "data-package-catalog",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "resources": [
            {
                "name": "1.0.0",
                "profile": "data-package",
                "format": "json",
                "path": "datapackage-019b57a1-0000-7000-8000-000000000001.json",
                "fdl:version": "1.0.0",
                "fdl:commit": "019b57a1-0000-7000-8000-000000000001",
            }
        ],
    }
    assert not catalog.is_valid(missing_required)

    # Empty withdrawal reason must fail.
    empty_withdrawn = {
        "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
        "profile": "data-package-catalog",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "resources": [
            {
                "name": "1.0.0",
                "profile": "data-package",
                "format": "json",
                "path": "commits/019b57a1-0000-7000-8000-000000000001.json",
                "fdl:version": "1.0.0",
                "fdl:commit": "019b57a1-0000-7000-8000-000000000001",
                "fdl:withdrawn": "",
            }
        ],
    }
    assert not catalog.is_valid(empty_withdrawn)


def test_catalog_accepts_expired_entries_without_hash_and_requires_timestamps() -> None:
    catalog = compile_schema(CATALOG)
    sha = "d" * 64

    # FDL 2.0 expired entry: manifest deleted, so hash and fdl:catalog are absent.
    expired_without_hash = {
        "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
        "profile": "data-package-catalog",
        "id": "019a3c4e-7b2a-7000-8000-000000000001",
        "name": "shop",
        "resources": [
            {
                "name": "1.0.0",
                "profile": "data-package",
                "format": "json",
                "path": "datapackage-019b57a1-0000-7000-8000-000000000001.json",
                "created": "2026-12-25T01:19:50Z",
                "fdl:version": "1.0.0",
                "fdl:commit": "019b57a1-0000-7000-8000-000000000001",
                "fdl:published": "2026-12-25T01:20:00Z",
                "fdl:expired": "2026-12-29T04:00:00Z",
            }
        ],
    }
    assert catalog.is_valid(expired_without_hash), list(
        catalog.iter_errors(expired_without_hash)
    )

    # Legacy expired entry that still retains hash also passes.
    expired_with_hash = copy.deepcopy(expired_without_hash)
    expired_with_hash["resources"][0]["hash"] = f"sha256:{sha}"
    assert catalog.is_valid(expired_with_hash)

    # Expired entry without created or fdl:published must still fail.
    expired_missing_created = copy.deepcopy(expired_without_hash)
    del expired_missing_created["resources"][0]["created"]
    assert not catalog.is_valid(expired_missing_created)

    expired_missing_published = copy.deepcopy(expired_without_hash)
    del expired_missing_published["resources"][0]["fdl:published"]
    assert not catalog.is_valid(expired_missing_published)

    # Active entry (neither expired nor withdrawn) without hash must fail.
    active_missing_hash = copy.deepcopy(expired_without_hash)
    del active_missing_hash["resources"][0]["fdl:expired"]
    assert not catalog.is_valid(active_missing_hash)


def test_manifest_dependencies_and_definitions_use_version_and_commit_keys() -> None:
    manifest = compile_schema(MANIFEST)
    sha = "b" * 64

    valid = sample_manifest()
    valid["fdl:dependencies"] = [
        {
            "name": "places",
            "url": "https://data.example.org/places/",
            "id": "0199a000-0000-7000-8000-000000000001",
            "version": "2.1.3",
            "commit": "019b57a1-0000-7000-8000-000000000001",
            "hash": f"sha256:{sha}",
        }
    ]
    valid["fdl:definitions"] = [
        {
            "name": "acme",
            "url": "https://data.example.org/acme/",
            "id": "0198a000-0000-7000-8000-000000000001",
            "version": "1.0.0",
            "commit": "019a0000-0000-7000-8000-000000000001",
            "hash": f"sha256:{sha}",
            "entities": ["acme.customer"],
        }
    ]
    assert manifest.is_valid(valid), list(manifest.iter_errors(valid))

    # Legacy fdl:version / fdl:commit without version / commit must fail.
    legacy_dep = sample_manifest()
    legacy_dep["fdl:dependencies"] = [
        {
            "name": "places",
            "url": "https://data.example.org/places/",
            "id": "0199a000-0000-7000-8000-000000000001",
            "fdl:version": "2.1.3",
            "fdl:commit": "019b57a1-0000-7000-8000-000000000001",
            "hash": f"sha256:{sha}",
        }
    ]
    assert not manifest.is_valid(legacy_dep)

    legacy_def = sample_manifest()
    legacy_def["fdl:definitions"] = [
        {
            "name": "acme",
            "url": "https://data.example.org/acme/",
            "id": "0198a000-0000-7000-8000-000000000001",
            "fdl:version": "1.0.0",
            "fdl:commit": "019a0000-0000-7000-8000-000000000001",
            "hash": f"sha256:{sha}",
            "entities": ["acme.customer"],
        }
    ]
    assert not manifest.is_valid(legacy_def)


def test_dependency_names_reject_reserved_env_suffixes() -> None:
    dataset = compile_schema(DATASET)
    lock = compile_schema(LOCK)
    sha = "c" * 64
    dep = {"url": "https://data.example.org/x/", "version": "^1.0.0"}
    locked_dep = {
        "url": "https://data.example.org/x/",
        "requested": "^1.0.0",
        "id": "0199a000-0000-7000-8000-000000000001",
        "version": "1.0.0",
        "commit": "019b57a1-0000-7000-8000-000000000001",
        "path": "datapackage-019b57a1-0000-7000-8000-000000000001.json",
        "hash": f"sha256:{sha}",
    }
    locked_def = {
        "url": "https://data.example.org/x/",
        "requested": "^1.0.0",
        "id": "0198a000-0000-7000-8000-000000000001",
        "version": "1.0.0",
        "commit": "019a0000-0000-7000-8000-000000000001",
        "path": "datapackage-019a0000-0000-7000-8000-000000000001.json",
        "hash": f"sha256:{sha}",
        "entities": ["x.id"],
    }

    # Safe names (including non-colliding words and prefixes) pass in both dataset.json and lock.json.
    for ok_name in (
        "places",
        "version",
        "x_versions",
        "manifest_v2",
        "token_store",
    ):
        assert dataset.is_valid(
            {
                "name": "shop",
                "fdl:dependencies": {ok_name: dep},
                "fdl:definitions": {ok_name: dep},
            }
        ), f"dataset should accept dependency name {ok_name}"
        assert lock.is_valid(
            {
                "lockfileVersion": 1,
                "dependencies": {ok_name: locked_dep},
                "definitions": {ok_name: locked_def},
            }
        ), f"lock should accept dependency name {ok_name}"

    # Reserved suffixes colliding with FDL_DEP_<NAME>_{VERSION,MANIFEST,TOKEN} are rejected.
    for bad_name in (
        "x_version",
        "x_manifest",
        "x_token",
        "_version",
        "_manifest",
        "_token",
    ):
        assert not dataset.is_valid(
            {"name": "shop", "fdl:dependencies": {bad_name: dep}}
        ), f"dataset fdl:dependencies should reject {bad_name}"
        assert not dataset.is_valid(
            {"name": "shop", "fdl:definitions": {bad_name: dep}}
        ), f"dataset fdl:definitions should reject {bad_name}"
        assert not lock.is_valid(
            {"lockfileVersion": 1, "dependencies": {bad_name: locked_dep}}
        ), f"lock dependencies should reject {bad_name}"
        assert not lock.is_valid(
            {"lockfileVersion": 1, "definitions": {bad_name: locked_def}}
        ), f"lock definitions should reject {bad_name}"
