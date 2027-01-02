"""The package carries logical descriptions. Iceberg owns recursive column types and IDs."""

import copy
from typing import Any

import pytest

from fdl import ducklake, manifest, table
from fdl.descriptions import check_manifest
from fdl.errors import FdlError
from fdl.manifest import MANIFEST_SCHEMA
from fdl.uuidv7 import now_v7


def _manifest() -> dict[str, Any]:
    # DuckLake stores MAP(VARCHAR, STRUCT(xs INTEGER[]))[] as parent-linked rows.
    rows = [
        (2, "element", "map", 1),
        (3, "key", "varchar", 2),
        (4, "value", "struct", 2),
        (5, "xs", "list", 4),
        (6, "element", "int32", 5),
    ]
    field = ducklake._nested(rows, 1, "list")
    field.update({"name": "entries", "type": "array", "fdl:id": 1})
    return {
        "$schema": MANIFEST_SCHEMA,
        "id": str(now_v7()),
        "name": "sample",
        "fdl:commit": str(now_v7()),
        "created": "2026-01-01T00:00:00Z",
        "resources": [{
            "name": "main.t",
            "type": "table",
            "format": "parquet",
            "schema": {"fields": [field]},
        }],
    }


def test_nested_writer_output() -> None:
    package = _manifest()
    resource = package["resources"][0]
    resource["fdl:lastColumnId"] = 12  # IDs 7 through 12 have been retired.
    physical = table.schema(resource, "en")
    expected = copy.deepcopy(resource["schema"])
    manifest.omit_physical_schema(resource)
    assert resource["schema"]["fields"] == [{"name": "entries", "type": "array"}]
    assert "fdl:lastColumnId" not in resource
    check_manifest(package)
    table.restore_schema(resource, physical, 12)
    assert resource["schema"] == expected
    assert resource["fdl:lastColumnId"] == 12


@pytest.mark.parametrize("key", ["fdl:id", "fdl:type", "fdl:fields", "fdl:key", "fdl:value", "fdl:element"])
def test_descriptor_rejects_nested_layout(key: str) -> None:
    package = _manifest()
    resource = package["resources"][0]
    manifest.omit_physical_schema(resource)
    resource["schema"]["fields"][0][key] = 1
    with pytest.raises(FdlError):
        check_manifest(package)


@pytest.mark.parametrize(("path", "key", "invalid"), [
    ("list", "element", 123),
    ("list", "element-id", None),
    ("list", "element-id", 1),
    ("map", "key", None),
    ("map", "value", False),
    ("map", "value-id", 2**31),
    ("map", "key-id", 0),
    ("map", "key-id", True),
    ("struct", "fields", []),
    ("struct", "fields", [1]),
    ("struct", "fields", None),
    ("member", "name", None),
    ("member", "name", ""),
    ("member", "id", 6),
    ("integer", "element-id", None),
    ("integer", "element", 2),
])
def test_malformed_nested_node(path: str, key: str, invalid: Any) -> None:
    resource = _manifest()["resources"][0]
    physical = table.schema(resource, "en")
    manifest.omit_physical_schema(resource)
    outer = physical["fields"][0]["type"]
    mapping = outer["element"]
    struct = mapping["value"]
    member = struct["fields"][0]
    target = {
        "list": outer,
        "map": mapping,
        "struct": struct,
        "member": member,
        "integer": member["type"],
    }[path]
    if invalid is None:
        del target[key]
    else:
        target[key] = invalid
    with pytest.raises(FdlError):
        table.restore_schema(resource, physical, 6)
