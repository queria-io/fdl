"""The commit schema must validate the same recursive nodes that writers produce."""

from typing import Any

import pytest

from fdl import ducklake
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
    check_manifest(_manifest())


@pytest.mark.parametrize(("path", "key", "invalid"), [
    ("list", "fdl:element", 123),
    ("list", "fdl:element", None),
    ("list", "fdl:id", None),
    ("list", "fdl:fields", []),
    ("map", "fdl:key", None),
    ("map", "fdl:value", False),
    ("map", "fdl:value", None),
    ("key", "fdl:type", ""),
    ("key", "fdl:id", 0),
    ("key", "fdl:id", 2**31),
    ("struct", "fdl:fields", []),
    ("struct", "fdl:fields", [1]),
    ("struct", "fdl:fields", None),
    ("member", "name", None),
    ("member", "name", ""),
    ("integer", "fdl:id", None),
    ("integer", "fdl:type", None),
    ("integer", "fdl:type", 2),
    ("integer", "fdl:element", {"fdl:type": "int", "fdl:id": 7}),
])
def test_malformed_nested_node(path: str, key: str, invalid: Any) -> None:
    package = _manifest()
    outer = package["resources"][0]["schema"]["fields"][0]
    mapping = outer["fdl:element"]
    struct = mapping["fdl:value"]
    member = struct["fdl:fields"][0]
    field = {
        "list": outer,
        "map": mapping,
        "key": mapping["fdl:key"],
        "struct": struct,
        "member": member,
        "integer": member["fdl:element"],
    }[path]
    if invalid is None:
        del field[key]
    else:
        field[key] = invalid
    with pytest.raises(FdlError):
        check_manifest(package)
