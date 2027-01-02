"""Unit tests for Iceberg v3 Puffin/Avro, REST catalog, diff, and expire safety."""

from __future__ import annotations

import json
from pathlib import Path
import struct
import zlib

import pyroaring
import pytest

from fdl import diff, expire, manifest, rest, store, table
from fdl.errors import FdlError
from fdl.uuidv7 import now_v7


def test_deletion_vector_and_puffin_roundtrip(tmp_path: Path) -> None:
    positions = [0, 3, 4, 70_000, 5_000_000_000]
    blob = table.deletion_vector(positions)
    puf_path = tmp_path / "deletes.puffin"
    table._write_puffin(
        puf_path,
        [blob],
        [
            {
                "type": "deletion-vector-v1",
                "fields": [table.ROW_POSITION_FIELD_ID],
                "snapshot-id": -1,
                "sequence-number": -1,
                "offset": 4,
                "length": len(blob),
                "properties": {
                    "referenced-data-file": "https://example.org/a.parquet",
                    "cardinality": "5",
                },
            }
        ],
        {"created-by": "fdl"},
    )
    puf = puf_path.read_bytes()
    assert puf.startswith(b"PFA1")
    assert puf.endswith(b"PFA1")
    extracted = puf[4 : 4 + len(blob)]
    length = struct.unpack(">I", extracted[:4])[0]
    body = extracted[4 : 4 + length]
    assert body[:4] == bytes([0xD1, 0xD3, 0x39, 0x64])
    crc = struct.unpack(">I", extracted[4 + length :])[0]
    assert crc == (zlib.crc32(body) & 0xFFFFFFFF)
    bm = pyroaring.BitMap64.deserialize(body[4:])
    assert list(bm) == positions


def test_rest_catalog_bottom_up_order() -> None:
    cat = rest.Catalog()
    loc = "https://example.org/catalog/id/main.t/metadata/v1.metadata.json"
    meta = {"format-version": 3, "current-snapshot-id": 42}
    cat.add("main.t", loc, meta)
    objs = cat.responses(lambda p: p)
    assert [k for k, _ in objs] == [
        "namespaces/main/tables/t",
        "namespaces/main/tables",
        "namespaces/main",
        "namespaces",
        "config",
    ]
    assert objs[0][1]["metadata-location"] == loc
    assert len(objs[4][1]["endpoints"]) == 4


def test_diff_tables_columns_and_nested_types() -> None:
    def pkg(fields):
        return {
            "title": {"en": "Shop"},
            "fdl:commit": "1",
            "resources": [{"name": "a", "schema": {"fields": fields}, "type": "table"}],
        }

    def lines(a, b):
        ch = diff.compare_with(
            a,
            b,
            lambda _n, _t: diff.TableData(rows=5),
            lambda _n, _t: diff.TableData(rows=5),
        )
        return [str(c) for c in ch]

    one = pkg([{"name": "x", "fdl:type": "int"}])
    two = pkg([{"name": "x", "fdl:type": "int"}, {"name": "y", "fdl:type": "string"}])
    lng = pkg([{"name": "x", "fdl:type": "long"}])
    assert lines(one, one) == []
    assert lines(one, two) == ["minor  main.a.y: column added"]
    assert lines(two, one) == ["major  main.a.y: column removed"]
    assert lines(one, lng) == ["major  main.a.x: type changed from int to long"]


def test_expire_shared_path_safety(tmp_path: Path) -> None:
    st = store.LocalStore(tmp_path)
    for bad in [
        "datapackage.json",
        "commits/HEAD",
        "rest/v1/config",
        "catalog/a.parquet",
        "releases/1.0.0.json",
        "expiration/record.json",
        "../x.parquet",
        "assets/arbitrary",
        "profiles/arbitrary.json",
        ".fdl-publish.lock",
    ]:
        with pytest.raises(FdlError):
            expire.check_shared(st, bad)

    expire.check_shared(st, "tables/main.t/data.parquet")
    expire.check_shared(st, "custom/data.parquet")
    expire.check_shared(st, f"commits/{now_v7()}.db")
    expire.check_shared(st, f"assets/{'0' * 64}")
    expire.check_shared(st, f"profiles/{'0' * 64}.json")


@pytest.mark.parametrize("key,old,new", [
    ("primaryKey", ["a"], ["b"]),
    ("uniqueKeys", [["a"]], [["b"]]),
    ("foreignKeys", [{"fields": ["a"], "reference": {"resource": "main.x", "fields": ["id"]}}],
                    [{"fields": ["a"], "reference": {"resource": "main.y", "fields": ["id"]}}]),
])
def test_key_guarantees(key, old, new):
    def compare(before, after):
        def package(value):
            schema = {key: value} if value else {}
            return {"resources": [{"type": "table", "name": "main.t", "schema": schema}]}

        def data(*_):
            return diff.TableData()

        return diff.level(diff.compare_with(package(before), package(after), data, data))

    assert compare(None, old) == diff.Level.MINOR
    assert compare(old, None) == diff.Level.MAJOR
    assert compare(old, new) == diff.Level.MAJOR


def test_existing_document_edit_is_patch():
    def package(content):
        return {"resources": [{"name": "README.md", "hash": content}]}

    changes = diff.compare_with(package("old"), package("new"), pytest.fail, pytest.fail)
    assert [str(c) for c in changes] == ["patch  document README.md: changed"]
