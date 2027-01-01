"""The direct Iceberg writer preserves the existing Avro bytes."""

from __future__ import annotations

import io
import json
from pathlib import Path

import fastavro
import pytest

from fdl import geometry, manifest, store, table
from fdl.host import Host
from fdl.uuidv7 import now_v7


@pytest.mark.parametrize("content", ["data", "deletes"])
def test_resolved_manifest_matches_original_header_rewrite(content):
    schema = {
        "type": "struct",
        "schema-id": 0,
        "fields": [{"name": "地点", "id": 1, "required": False, "type": "binary"}],
    }
    resolved = geometry.Geometry.resolve(schema, {
        "schema": {"fields": [{"fdl:id": 1, "fdl:type": "geometry"}]},
    }, lambda key: None, [])
    original = io.BytesIO()
    fastavro.writer(
        original, table._PARSED_MANIFEST_ENTRY_SCHEMA, [], codec="deflate",
        metadata={
            "schema": json.dumps(schema, separators=(",", ":"), ensure_ascii=False),
            "schema-id": "0", "partition-spec": "[]", "partition-spec-id": "0",
            "format-version": "3", "content": content,
        },
        sync_marker=table._AVRO_SYNC_MARKER,
    )
    expected = geometry.replace_schema(original.getvalue(), resolved.schema)
    actual = io.BytesIO()
    table._write_manifest_avro(actual, resolved.schema, content, [])
    assert actual.getvalue() == expected


@pytest.mark.parametrize("count", [0, 1, 64, 65])
def test_staging_and_manifest_lengths(tmp_path: Path, monkeypatch, count: int):
    resource = {
        "name": "main.items",
        "schema": {"fields": [{"name": "数量", "fdl:id": 1, "fdl:type": "long"}]},
    }
    files = [
        manifest.DataFile(manifest.StoredFile(f"tables/items/{i}.parquet", 100), rows=10)
        for i in range(count)
    ]
    target = Host("test", "https://example.org/", store.LocalStore(tmp_path))
    directory = table.tempfile.TemporaryDirectory
    calls = []

    def traced():
        calls.append(1)
        return directory()

    monkeypatch.setattr(table.tempfile, "TemporaryDirectory", traced)
    table.write_table(target, 42, resource, "ja", "catalog/main.items", now_v7(), None, files)
    assert len(calls) == int(count > 64)
    folder = tmp_path / "catalog/main.items/metadata"
    with (folder / "snap-1.avro").open("rb") as f:
        record, = fastavro.reader(f)
    assert record["manifest_length"] == (folder / "data.avro").stat().st_size
    assert record["added_files_count"] == count
    with (folder / "data.avro").open("rb") as f:
        assert len(list(fastavro.reader(f))) == count
