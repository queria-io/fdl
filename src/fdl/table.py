"""The Iceberg metadata of one table of a commit on a host."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import date, datetime, timedelta, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import struct
import tempfile
from typing import Any, BinaryIO
import uuid
import zlib

import fastavro
import pyroaring

from fdl.errors import FdlError
from fdl.host import Host
from fdl.manifest import DataFile
from fdl.store import CatalogWrites, LocalStore, S3Store, Store, check_key

# The Iceberg files of a table. The last one makes the table readable.
METADATA: tuple[str, ...] = (
    "metadata/data.avro",
    "data/deletes.puffin",
    "metadata/deletes.avro",
    "metadata/snap-1.avro",
    "metadata/v1.metadata.json",
)

# Iceberg's reserved field ID for the row position (`_pos`).
ROW_POSITION_FIELD_ID = 2_147_483_545

_PUFFIN_MAGIC = b"PFA1"
_DELETION_VECTOR_V1 = "deletion-vector-v1"
_AVRO_SYNC_MARKER = hashlib.md5(b"fdl-iceberg-v3").digest()
_EPOCH_DATE = date(1970, 1, 1)

_MANIFEST_ENTRY_SCHEMA_V3: dict[str, Any] = {
    "type": "record",
    "name": "manifest_entry",
    "fields": [
        {"name": "status", "type": "int", "field-id": 0},
        {"name": "snapshot_id", "type": ["null", "long"], "default": None, "field-id": 1},
        {"name": "sequence_number", "type": ["null", "long"], "default": None, "field-id": 3},
        {"name": "file_sequence_number", "type": ["null", "long"], "default": None, "field-id": 4},
        {
            "name": "data_file",
            "type": {
                "type": "record",
                "name": "r2",
                "fields": [
                    {"name": "content", "type": "int", "field-id": 134},
                    {"name": "file_path", "type": "string", "field-id": 100},
                    {"name": "file_format", "type": "string", "field-id": 101},
                    {
                        "name": "partition",
                        "type": {
                            "type": "record",
                            "name": "r102",
                            "fields": [],
                        },
                        "field-id": 102,
                    },
                    {"name": "record_count", "type": "long", "field-id": 103},
                    {"name": "file_size_in_bytes", "type": "long", "field-id": 104},
                    {
                        "name": "column_sizes",
                        "type": [
                            "null",
                            {
                                "type": "array",
                                "logicalType": "map",
                                "items": {
                                    "type": "record",
                                    "name": "k117_v118",
                                    "fields": [
                                        {"name": "key", "type": "int", "field-id": 117},
                                        {"name": "value", "type": "long", "field-id": 118},
                                    ],
                                },
                            },
                        ],
                        "default": None,
                        "field-id": 108,
                    },
                    {
                        "name": "value_counts",
                        "type": [
                            "null",
                            {
                                "type": "array",
                                "logicalType": "map",
                                "items": {
                                    "type": "record",
                                    "name": "k119_v120",
                                    "fields": [
                                        {"name": "key", "type": "int", "field-id": 119},
                                        {"name": "value", "type": "long", "field-id": 120},
                                    ],
                                },
                            },
                        ],
                        "default": None,
                        "field-id": 109,
                    },
                    {
                        "name": "null_value_counts",
                        "type": [
                            "null",
                            {
                                "type": "array",
                                "logicalType": "map",
                                "items": {
                                    "type": "record",
                                    "name": "k121_v122",
                                    "fields": [
                                        {"name": "key", "type": "int", "field-id": 121},
                                        {"name": "value", "type": "long", "field-id": 122},
                                    ],
                                },
                            },
                        ],
                        "default": None,
                        "field-id": 110,
                    },
                    {
                        "name": "nan_value_counts",
                        "type": [
                            "null",
                            {
                                "type": "array",
                                "logicalType": "map",
                                "items": {
                                    "type": "record",
                                    "name": "k138_v139",
                                    "fields": [
                                        {"name": "key", "type": "int", "field-id": 138},
                                        {"name": "value", "type": "long", "field-id": 139},
                                    ],
                                },
                            },
                        ],
                        "default": None,
                        "field-id": 137,
                    },
                    {
                        "name": "lower_bounds",
                        "type": [
                            "null",
                            {
                                "type": "array",
                                "logicalType": "map",
                                "items": {
                                    "type": "record",
                                    "name": "k126_v127",
                                    "fields": [
                                        {"name": "key", "type": "int", "field-id": 126},
                                        {"name": "value", "type": "bytes", "field-id": 127},
                                    ],
                                },
                            },
                        ],
                        "default": None,
                        "field-id": 125,
                    },
                    {
                        "name": "upper_bounds",
                        "type": [
                            "null",
                            {
                                "type": "array",
                                "logicalType": "map",
                                "items": {
                                    "type": "record",
                                    "name": "k129_v130",
                                    "fields": [
                                        {"name": "key", "type": "int", "field-id": 129},
                                        {"name": "value", "type": "bytes", "field-id": 130},
                                    ],
                                },
                            },
                        ],
                        "default": None,
                        "field-id": 128,
                    },
                    {
                        "name": "key_metadata",
                        "type": ["null", "bytes"],
                        "default": None,
                        "field-id": 131,
                    },
                    {
                        "name": "split_offsets",
                        "type": ["null", {"type": "array", "items": "long", "element-id": 133}],
                        "default": None,
                        "field-id": 132,
                    },
                    {
                        "name": "equality_ids",
                        "type": ["null", {"type": "array", "items": "int", "element-id": 136}],
                        "default": None,
                        "field-id": 135,
                    },
                    {
                        "name": "sort_order_id",
                        "type": ["null", "int"],
                        "default": None,
                        "field-id": 140,
                    },
                    {
                        "name": "first_row_id",
                        "type": ["null", "long"],
                        "default": None,
                        "field-id": 142,
                    },
                    {
                        "name": "referenced_data_file",
                        "type": ["null", "string"],
                        "default": None,
                        "field-id": 143,
                    },
                    {
                        "name": "content_offset",
                        "type": ["null", "long"],
                        "default": None,
                        "field-id": 144,
                    },
                    {
                        "name": "content_size_in_bytes",
                        "type": ["null", "long"],
                        "default": None,
                        "field-id": 145,
                    },
                ],
            },
            "field-id": 2,
        },
    ],
}

_MANIFEST_LIST_SCHEMA_V3: dict[str, Any] = {
    "type": "record",
    "name": "manifest_file",
    "fields": [
        {"name": "manifest_path", "type": "string", "field-id": 500},
        {"name": "manifest_length", "type": "long", "field-id": 501},
        {"name": "partition_spec_id", "type": "int", "field-id": 502},
        {"name": "content", "type": "int", "field-id": 517},
        {"name": "sequence_number", "type": "long", "field-id": 515},
        {"name": "min_sequence_number", "type": "long", "field-id": 516},
        {"name": "added_snapshot_id", "type": "long", "field-id": 503},
        {"name": "added_files_count", "type": "int", "field-id": 504},
        {"name": "existing_files_count", "type": "int", "field-id": 505},
        {"name": "deleted_files_count", "type": "int", "field-id": 506},
        {"name": "added_rows_count", "type": "long", "field-id": 512},
        {"name": "existing_rows_count", "type": "long", "field-id": 513},
        {"name": "deleted_rows_count", "type": "long", "field-id": 514},
        {
            "name": "partitions",
            "type": [
                "null",
                {
                    "type": "array",
                    "items": {
                        "type": "record",
                        "name": "r508",
                        "fields": [
                            {"name": "contains_null", "type": "boolean", "field-id": 509},
                            {
                                "name": "contains_nan",
                                "type": ["null", "boolean"],
                                "default": None,
                                "field-id": 518,
                            },
                            {
                                "name": "lower_bound",
                                "type": ["null", "bytes"],
                                "default": None,
                                "field-id": 510,
                            },
                            {
                                "name": "upper_bound",
                                "type": ["null", "bytes"],
                                "default": None,
                                "field-id": 511,
                            },
                        ],
                    },
                    "element-id": 508,
                },
            ],
            "default": None,
            "field-id": 507,
        },
        {"name": "key_metadata", "type": ["null", "bytes"], "default": None, "field-id": 519},
        {"name": "first_row_id", "type": ["null", "long"], "default": None, "field-id": 520},
    ],
}

_PARSED_MANIFEST_ENTRY_SCHEMA = fastavro.parse_schema(_MANIFEST_ENTRY_SCHEMA_V3)
_PARSED_MANIFEST_LIST_SCHEMA = fastavro.parse_schema(_MANIFEST_LIST_SCHEMA_V3)


def table_keys(table: str, files: list[DataFile]) -> list[tuple[str, int | None]]:
    """The Iceberg files of a table, in the order they are written."""
    has_deletes = any(f.deletes is not None or f.vector is not None for f in files)
    names = [name for name in METADATA if has_deletes or "deletes" not in name]
    return [(f"{table}/{name}", None) for name in names]


def write_table(
    host: Host,
    sequence: int,
    resource: dict[str, Any],
    language: str,
    table: str,
    table_uuid: uuid.UUID,
    local_commit: Any | None,
    data_files: list[DataFile],
    *,
    uploads: CatalogWrites | None = None,
) -> dict[str, Any]:
    """Write Iceberg v3 metadata, manifests, deletion vectors, and table metadata JSON."""
    from fdl import ducklake, geometry as geometry_mod, local as local_mod

    check_key(table)
    # Small append-only tables need just two Avro objects. Keep the
    # disk-backed path for deletion vectors and large inventories.
    in_memory = (
        isinstance(host.store, (LocalStore, S3Store))
        and len(data_files) <= 64
        and not any(df.deletes is not None or df.vector is not None for df in data_files)
    )
    avro: dict[str, bytes] = {}
    with nullcontext() if in_memory else tempfile.TemporaryDirectory() as directory:
        staging = Path(directory) if directory is not None else None

        @contextmanager
        def _output(rel: str) -> Iterator[BinaryIO]:
            if staging is None:
                with io.BytesIO() as buffer:
                    yield buffer
                    avro[rel] = buffer.getvalue()
            else:
                with (staging / rel).open("wb") as f:
                    yield f

        location = f"{host.url}{table}"

        def public(rel: str) -> str:
            return f"{location}/{rel}"

        def input_store(key: str) -> Store:
            if local_commit is not None:
                return local_commit.input(key)
            return host.store

        def data_url(key: str) -> str:
            if local_commit is not None:
                return local_commit.data_url(key)
            return f"{host.url}{key}"

        if staging is not None:
            (staging / "metadata").mkdir(parents=True, exist_ok=True)

        schema_dict = schema(resource, language)
        field_map = _collect_primitive_fields(schema_dict)

        try:
            geo = geometry_mod.Geometry.resolve(
                schema_dict, resource, input_store, data_files
            )
        except Exception as exc:
            raise FdlError(f"resolving geometry for {table}: {exc}") from exc

        snapshot_id = sequence

        data_entries: list[dict[str, Any]] = []
        total_rows = 0
        total_bytes = 0
        for df in data_files:
            path = df.file.path
            nbytes = df.file.require_bytes()
            rows = df.row_count()
            total_rows += rows
            total_bytes += nbytes

            # Null counts of top-level columns; their value counts are the file's rows.
            nulls: dict[int, int] = {}
            for raw_id, n in df.nulls.items():
                try:
                    cid = int(raw_id)
                except (ValueError, TypeError):
                    continue
                if (
                    isinstance(n, int)
                    and not isinstance(n, bool)
                    and 0 <= n <= rows
                    and cid in field_map
                ):
                    nulls[cid] = n

            lower_map = _bounds(field_map, df.lower, upper=False)
            upper_map = _bounds(field_map, df.upper, upper=True)

            data_entries.append(
                {
                    "status": 1,
                    "snapshot_id": snapshot_id,
                    "sequence_number": sequence,
                    "file_sequence_number": sequence,
                    "data_file": {
                        "content": 0,
                        "file_path": data_url(path),
                        "file_format": "PARQUET",
                        "partition": {},
                        "record_count": rows,
                        "file_size_in_bytes": nbytes,
                        "column_sizes": None,
                        "value_counts": _kv_list({cid: rows for cid in nulls}),
                        "null_value_counts": _kv_list(nulls),
                        "nan_value_counts": None,
                        "lower_bounds": _kv_list(lower_map),
                        "upper_bounds": _kv_list(upper_map),
                        "key_metadata": None,
                        "split_offsets": None,
                        "equality_ids": None,
                        "sort_order_id": None,
                        "first_row_id": None,
                        "referenced_data_file": None,
                        "content_offset": None,
                        "content_size_in_bytes": None,
                    },
                }
            )

        with _output("metadata/data.avro") as f:
            _write_manifest_avro(f, geo.schema, content="data", entries=data_entries)
            data_manifest_length = f.tell()

        manifests: list[dict[str, Any]] = [
            {
                "manifest_path": public("metadata/data.avro"),
                "manifest_length": data_manifest_length,
                "partition_spec_id": 0,
                "content": 0,
                "sequence_number": sequence,
                "min_sequence_number": sequence,
                "added_snapshot_id": snapshot_id,
                "added_files_count": len(data_files),
                "existing_files_count": 0,
                "deleted_files_count": 0,
                "added_rows_count": total_rows,
                "existing_rows_count": 0,
                "deleted_rows_count": 0,
                "partitions": [],
                "key_metadata": None,
                "first_row_id": 0,
            }
        ]

        # Deleted rows become deletion vectors in one Puffin file per table.
        # The vectors name data files by URL, so they are generated for each host.
        deletes = [
            df for df in data_files if df.deletes is not None or df.vector is not None
        ]
        deleted_rows = 0
        if deletes:
            assert staging is not None
            puffin_rel = "data/deletes.puffin"
            puffin_path = staging / puffin_rel
            puffin_path.parent.mkdir(parents=True, exist_ok=True)
            # Blobs follow the 4-byte Puffin magic, uncompressed and in order.
            offset = 4
            blobs_data: list[bytes] = []
            blobs_meta: list[dict[str, Any]] = []
            vectors: list[tuple[str, int, int, int]] = []

            for deleted in deletes:
                data_path = deleted.file.path
                if deleted.vector is not None:
                    blob_bytes = deleted.vector
                    del_rows = deleted.deletes.row_count() if deleted.deletes else deleted.vector_rows
                else:
                    assert deleted.deletes is not None
                    del_path = deleted.deletes.file.path
                    del_rows = deleted.deletes.row_count()
                    obj = input_store(del_path).read(del_path)
                    if obj is None:
                        raise FdlError(f"missing {del_path}")
                    pos_file = staging / "positions.parquet"
                    pos_file.write_bytes(obj.bytes)
                    pos_list = ducklake.positions(pos_file)
                    if len(pos_list) != del_rows:
                        raise FdlError(
                            f"{del_path} holds {len(pos_list)} positions, "
                            f"the commit says {del_rows}"
                        )
                    blob_bytes = deletion_vector(pos_list)

                length = len(blob_bytes)
                referenced = data_url(data_path)
                blobs_data.append(blob_bytes)
                blobs_meta.append(
                    {
                        "type": _DELETION_VECTOR_V1,
                        "fields": [ROW_POSITION_FIELD_ID],
                        # Puffin v1 requires -1 here. The Iceberg manifest carries the sequence.
                        "snapshot-id": -1,
                        "sequence-number": -1,
                        "offset": offset,
                        "length": length,
                        "properties": {
                            "referenced-data-file": referenced,
                            "cardinality": str(del_rows),
                        },
                    }
                )
                vectors.append((referenced, offset, length, del_rows))
                offset += length
                deleted_rows += del_rows

            _write_puffin(
                puffin_path,
                blobs_data,
                blobs_meta,
                # Without the version: pushing a commit again has to write the same bytes.
                {"created-by": "fdl"},
            )
            puffin_size = puffin_path.stat().st_size

            delete_entries: list[dict[str, Any]] = []
            for referenced, vec_offset, vec_length, vec_rows in vectors:
                delete_entries.append(
                    {
                        "status": 1,
                        "snapshot_id": snapshot_id,
                        "sequence_number": sequence,
                        "file_sequence_number": sequence,
                        "data_file": {
                            "content": 1,
                            "file_path": public(puffin_rel),
                            "file_format": "PUFFIN",
                            "partition": {},
                            "record_count": vec_rows,
                            "file_size_in_bytes": puffin_size,
                            "column_sizes": None,
                            "value_counts": None,
                            "null_value_counts": None,
                            "nan_value_counts": None,
                            "lower_bounds": None,
                            "upper_bounds": None,
                            "key_metadata": None,
                            "split_offsets": None,
                            "equality_ids": None,
                            "sort_order_id": None,
                            "first_row_id": None,
                            "referenced_data_file": referenced,
                            "content_offset": vec_offset,
                            "content_size_in_bytes": vec_length,
                        },
                    }
                )

            with _output("metadata/deletes.avro") as f:
                _write_manifest_avro(f, geo.schema, content="deletes", entries=delete_entries)
                deletes_manifest_length = f.tell()

            manifests.append(
                {
                    "manifest_path": public("metadata/deletes.avro"),
                    "manifest_length": deletes_manifest_length,
                    "partition_spec_id": 0,
                    "content": 1,
                    "sequence_number": sequence,
                    "min_sequence_number": sequence,
                    "added_snapshot_id": snapshot_id,
                    "added_files_count": len(vectors),
                    "existing_files_count": 0,
                    "deleted_files_count": 0,
                    "added_rows_count": deleted_rows,
                    "existing_rows_count": 0,
                    "deleted_rows_count": 0,
                    "partitions": [],
                    "key_metadata": None,
                    "first_row_id": None,
                }
            )

        with _output("metadata/snap-1.avro") as f:
            _write_manifest_list_avro(f, snapshot_id, sequence, manifests)

        summary: dict[str, str] = {
            "operation": "append",
            "added-data-files": str(len(data_files)),
            "added-records": str(total_rows),
            "added-files-size": str(total_bytes),
            "total-data-files": str(len(data_files)),
            "total-records": str(total_rows),
            "total-files-size": str(total_bytes),
        }
        if deleted_rows > 0:
            summary["added-delete-files"] = str(len(deletes))
            summary["total-delete-files"] = str(len(deletes))
            summary["added-position-deletes"] = str(deleted_rows)
            summary["total-position-deletes"] = str(deleted_rows)

        raw_last_id = resource.get("fdl:lastColumnId")
        if isinstance(raw_last_id, int) and not isinstance(raw_last_id, bool):
            last_id = max(raw_last_id, _highest_field_id(schema_dict))
        else:
            last_id = _highest_field_id(schema_dict)

        properties: dict[str, str] = {}
        comment = _text(resource, language)
        if comment is not None:
            # Iceberg has no field for it. Engines keep table comments here.
            properties["comment"] = comment

        document: dict[str, Any] = {
            "format-version": 3,
            "table-uuid": str(table_uuid),
            "location": location,
            "last-sequence-number": sequence,
            "last-updated-ms": sequence,
            "last-column-id": last_id,
            "current-schema-id": 0,
            "schemas": [schema_dict],
            "default-spec-id": 0,
            "partition-specs": [{"spec-id": 0, "fields": []}],
            "last-partition-id": 999,
            "default-sort-order-id": 0,
            "sort-orders": [{"order-id": 0, "fields": []}],
            "properties": properties,
            "current-snapshot-id": snapshot_id,
            "next-row-id": total_rows,
            "refs": {
                "main": {
                    "snapshot-id": snapshot_id,
                    "type": "branch",
                }
            },
            "snapshots": [
                {
                    "snapshot-id": snapshot_id,
                    "sequence-number": sequence,
                    "timestamp-ms": sequence,
                    "manifest-list": public("metadata/snap-1.avro"),
                    "summary": summary,
                    "schema-id": 0,
                    "first-row-id": 0,
                    "added-rows": total_rows,
                }
            ],
            "snapshot-log": [
                {
                    "timestamp-ms": sequence,
                    "snapshot-id": snapshot_id,
                }
            ],
            "metadata-log": [],
        }

        geo.apply(document, last_id)
        local_mod.annotate(document, data_files)

        # Dependencies first. Concurrent pushes of this commit may have already
        # installed a complete object. Never overwrite it beneath a reader.
        for rel in METADATA[:4]:
            key = f"{table}/{rel}"
            if staging is None:
                if rel not in avro:
                    continue
                data = avro[rel]
                size = len(data)
                if uploads:
                    created = uploads.create(key, data, binary=True)
                elif isinstance(host.store, S3Store):
                    created = host.store.create_binary(key, data, "application/octet-stream")
                else:
                    created = host.store.create(key, data)
            else:
                staged_file = staging / rel
                if not staged_file.exists():
                    continue
                size = staged_file.stat().st_size
                created = host.store.upload(key, staged_file, None)
            if not created and host.store.matches(key, None, size) is not True:
                raise FdlError(
                    f"missing or conflicting Iceberg object after concurrent push: {key}"
                )

        meta_key = f"{table}/metadata/v1.metadata.json"
        meta_bytes = json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode(
            "utf-8"
        )
        create = uploads.create if uploads else host.store.create
        if not create(meta_key, meta_bytes):
            return verify_table(host, table, table_uuid, sequence)
        return document


def verify_table(
    host: Host,
    table: str,
    table_uuid: uuid.UUID,
    sequence: int,
) -> dict[str, Any]:
    """Verify existing Iceberg metadata on the host after a concurrent write."""
    key = f"{table}/metadata/v1.metadata.json"
    existing = host.store.read(key)
    if existing is None:
        raise FdlError(f"missing Iceberg metadata for {table}")
    try:
        current = json.loads(existing.bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FdlError(f"invalid Iceberg metadata for {table}: {exc}") from exc
    snapshots = current.get("snapshots") if isinstance(current, dict) else None
    first_snap = snapshots[0] if isinstance(snapshots, list) and snapshots else {}
    if (
        not isinstance(current, dict)
        or current.get("location") != f"{host.url}{table}"
        or current.get("table-uuid") != str(table_uuid)
        or current.get("current-snapshot-id") != sequence
        or current.get("last-sequence-number") != sequence
        or not isinstance(first_snap, dict)
        or first_snap.get("snapshot-id") != sequence
        or first_snap.get("sequence-number") != sequence
    ):
        raise FdlError(f"conflicting Iceberg metadata for {table}")
    return current


def deletion_vector(positions: list[int]) -> bytes:
    """A `deletion-vector-v1` blob: big-endian length, magic, the positions as a
    portable 64-bit Roaring bitmap, and a big-endian CRC-32 of magic and bitmap.
    """
    bitmap = pyroaring.BitMap64(positions)
    body = b"\xd1\xd3\x39\x64" + bitmap.serialize()
    crc = zlib.crc32(body) & 0xFFFFFFFF
    return struct.pack(">I", len(body)) + body + struct.pack(">I", crc)


def _write_puffin(
    path: Path,
    blobs_data: list[bytes],
    blobs_meta: list[dict[str, Any]],
    properties: dict[str, str],
) -> None:
    footer_obj = {
        "blobs": blobs_meta,
        "properties": properties,
    }
    footer_bytes = json.dumps(footer_obj, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    with path.open("wb") as f:
        f.write(_PUFFIN_MAGIC)
        for blob in blobs_data:
            f.write(blob)
        f.write(_PUFFIN_MAGIC)
        f.write(footer_bytes)
        f.write(struct.pack("<I", len(footer_bytes)))
        f.write(struct.pack("<I", 0))
        f.write(_PUFFIN_MAGIC)


def _write_manifest_avro(
    f: BinaryIO,
    schema_dict: dict[str, Any],
    content: str,
    entries: list[dict[str, Any]],
) -> None:
    metadata = {
        # Match the former header rewrite, including escaped non-ASCII text.
        "schema": json.dumps(schema_dict, separators=(",", ":")),
        "schema-id": "0",
        "partition-spec": "[]",
        "partition-spec-id": "0",
        "format-version": "3",
        "content": content,
    }
    fastavro.writer(
        f,
        _PARSED_MANIFEST_ENTRY_SCHEMA,
        entries,
        codec="deflate",
        metadata=metadata,
        sync_marker=_AVRO_SYNC_MARKER,
    )


def _write_manifest_list_avro(
    f: BinaryIO,
    snapshot_id: int,
    sequence: int,
    manifests: list[dict[str, Any]],
) -> None:
    metadata = {
        "snapshot-id": str(snapshot_id),
        "parent-snapshot-id": "null",
        "sequence-number": str(sequence),
        "format-version": "3",
    }
    fastavro.writer(
        f,
        _PARSED_MANIFEST_LIST_SCHEMA,
        manifests,
        codec="deflate",
        metadata=metadata,
        sync_marker=_AVRO_SYNC_MARKER,
    )


def _kv_list(mapping: dict[int, Any]) -> list[dict[str, Any]] | None:
    if not mapping:
        return None
    return [{"key": k, "value": mapping[k]} for k in sorted(mapping)]


def _bounds(
    field_map: dict[int, str],
    values: dict[str, Any] | None,
    upper: bool,
) -> dict[int, bytes]:
    """Column bounds of a data file, by field ID. A bound that does not convert
    exactly to the column's Iceberg type is left out: a reader then reads the file.
    `upper` says which side the values bound.
    """
    if not isinstance(values, dict):
        return {}
    out: dict[int, bytes] = {}
    for raw_id, val in values.items():
        if not isinstance(val, str):
            continue
        try:
            cid = int(raw_id)
        except (ValueError, TypeError):
            continue
        kind = field_map.get(cid)
        if kind is None:
            continue
        encoded = _datum_bytes(kind, val, upper)
        if encoded is not None:
            out[cid] = encoded
    return out


def _datum_bytes(kind: str, text: str, upper: bool) -> bytes | None:
    """Serialize a manifest bound string into Iceberg single-value binary format."""
    if kind == "boolean":
        if text in ("0", "false"):
            return b"\x00"
        if text in ("1", "true"):
            return b"\x01"
        return None
    if kind == "int":
        try:
            v = int(text)
        except ValueError:
            return None
        if -2_147_483_648 <= v <= 2_147_483_647:
            return struct.pack("<i", v)
        return None
    if kind == "long":
        try:
            v = int(text)
        except ValueError:
            return None
        if -9_223_372_036_854_775_808 <= v <= 9_223_372_036_854_775_807:
            return struct.pack("<q", v)
        return None
    if kind == "float":
        try:
            v = float(text)
        except ValueError:
            return None
        if not math.isfinite(v):
            return None
        # DuckLake writes 0.0 for a file that also holds -0.0, which Iceberg
        # orders first: widen a zero bound to cover both.
        if v == 0.0:
            v = 0.0 if upper else -0.0
        try:
            return struct.pack("<f", v)
        except OverflowError:
            return None
    if kind == "double":
        try:
            v = float(text)
        except ValueError:
            return None
        if not math.isfinite(v):
            return None
        if v == 0.0:
            v = 0.0 if upper else -0.0
        return struct.pack("<d", v)
    if kind == "string":
        return text.encode("utf-8")
    if kind == "date":
        d = _parse_date(text)
        if d is None:
            return None
        return struct.pack("<i", (d - _EPOCH_DATE).days)
    if kind == "time":
        micros = _parse_time_micros(text, upper)
        if micros is None:
            return None
        return struct.pack("<q", micros)
    if kind == "timestamp":
        micros = _parse_timestamp_micros(text, upper)
        if micros is None:
            return None
        return struct.pack("<q", micros)
    if kind == "timestamptz":
        micros = _parse_timestamptz_micros(text, upper)
        if micros is None:
            return None
        return struct.pack("<q", micros)
    if kind.startswith("decimal(") and kind.endswith(")"):
        inner = kind[len("decimal(") : -1]
        if "," not in inner:
            return None
        p_str, s_str = inner.split(",", 1)
        try:
            precision = int(p_str.strip())
            scale = int(s_str.strip())
        except ValueError:
            return None
        unscaled = _parse_decimal(text, precision, scale)
        if unscaled is None:
            return None
        return _int_to_min_be_bytes(unscaled)
    return None


def _parse_date(raw: str) -> date | None:
    s = raw.strip()
    parts = s.split("-")
    if len(parts) != 3:
        return None
    try:
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None
    if not (1 <= y <= 9999):
        return None
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _parse_fractional_nanos(frac: str) -> int | None:
    if not frac or not frac.isdigit():
        return None
    if len(frac) > 9:
        frac = frac[:9]
    return int(frac.ljust(9, "0"))


def _parse_time_micros(raw: str, upper: bool) -> int | None:
    s = raw.strip()
    if "." in s:
        hms, frac = s.split(".", 1)
        nanos = _parse_fractional_nanos(frac)
        if nanos is None or nanos >= 1_000_000_000:
            return None
    else:
        hms = s
        nanos = 0
    parts = hms.split(":")
    if len(parts) != 3:
        return None
    try:
        h, m, sec = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None
    if not (0 <= h <= 23 and 0 <= m <= 59 and 0 <= sec <= 59):
        return None
    micros = (h * 3600 + m * 60 + sec) * 1_000_000 + nanos // 1_000
    if upper and nanos % 1_000 != 0:
        micros += 1
    return micros if micros < 86_400_000_000 else None


def _parse_timestamp_micros(raw: str, upper: bool) -> int | None:
    s = raw.strip()
    sep = "T" if "T" in s else (" " if " " in s else None)
    if sep is None:
        return None
    date_part, time_part = s.split(sep, 1)
    d = _parse_date(date_part)
    if d is None:
        return None
    if "." in time_part:
        hms, frac = time_part.split(".", 1)
        nanos = _parse_fractional_nanos(frac)
        if nanos is None or nanos >= 1_000_000_000:
            return None
    else:
        hms = time_part
        nanos = 0
    parts = hms.split(":")
    if len(parts) != 3:
        return None
    try:
        h, m, sec = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None
    if not (0 <= h <= 23 and 0 <= m <= 59 and 0 <= sec <= 59):
        return None
    dt = datetime(d.year, d.month, d.day, h, m, sec, tzinfo=timezone.utc)
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    delta = dt - epoch
    micros = (delta.days * 86_400 + delta.seconds) * 1_000_000 + nanos // 1_000
    if upper and nanos % 1_000 != 0:
        micros += 1
    # Re-check year range after rounding up.
    try:
        check = epoch + timedelta(microseconds=micros)
    except OverflowError:
        return None
    return micros if (1 <= check.year <= 9999) else None


def _parse_timestamptz_micros(raw: str, upper: bool) -> int | None:
    s = raw.strip()
    if s.endswith(("Z", "z")):
        offset_secs = 0
        body = s[:-1]
    else:
        # Look for +HH:MM, -HH:MM, +HHMM, -HHMM, +HH, -HH after date part.
        sign_idx = max(s.rfind("+"), s.rfind("-"))
        if sign_idx < 10:
            return None
        body = s[:sign_idx]
        tz_str = s[sign_idx:]
        sign = 1 if tz_str[0] == "+" else -1
        tz_digits = tz_str[1:]
        if ":" in tz_digits:
            tz_parts = tz_digits.split(":")
            if len(tz_parts) not in (2, 3):
                return None
            try:
                th = int(tz_parts[0])
                tm = int(tz_parts[1])
                ts = int(tz_parts[2]) if len(tz_parts) == 3 else 0
            except ValueError:
                return None
        elif len(tz_digits) == 2:
            try:
                th, tm, ts = int(tz_digits), 0, 0
            except ValueError:
                return None
        elif len(tz_digits) == 4:
            try:
                th, tm, ts = int(tz_digits[:2]), int(tz_digits[2:]), 0
            except ValueError:
                return None
        else:
            return None
        if not (0 <= th <= 23 and 0 <= tm <= 59 and 0 <= ts <= 59):
            return None
        offset_secs = sign * (th * 3600 + tm * 60 + ts)

    local_micros = _parse_timestamp_micros(body, upper)
    if local_micros is None:
        return None
    utc_micros = local_micros - offset_secs * 1_000_000
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    try:
        check = epoch + timedelta(microseconds=utc_micros)
    except OverflowError:
        return None
    return utc_micros if (1 <= check.year <= 9999) else None


def _parse_decimal(raw: str, precision: int, scale: int) -> int | None:
    if precision <= 0 or scale < 0:
        return None
    neg = raw.startswith("-")
    digits = raw[1:] if neg else raw
    if "." in digits:
        whole, frac = digits.split(".", 1)
    else:
        whole, frac = digits, ""
    frac = frac.rstrip("0")
    if (
        not digits
        or (whole and not whole.isdigit())
        or (frac and not frac.isdigit())
        or len(frac) > scale
    ):
        return None
    unscaled_str = f"0{whole}{frac.ljust(scale, '0')}"
    v = int(unscaled_str)
    if v >= 10**precision:
        return None
    return -v if neg else v


def _int_to_min_be_bytes(v: int) -> bytes:
    if v == 0:
        return b"\x00"
    nbytes = ((v.bit_length() if v > 0 else (~v).bit_length()) + 8) // 8
    return v.to_bytes(nbytes, byteorder="big", signed=True)


def _text(described: dict[str, Any], language: str) -> str | None:
    """The title and description in one string, since Iceberg has no translations:
    in the dataset's default language (plain string in FDL 2.0, or language map in legacy manifests).
    """

    def pick(key: str) -> str | None:
        val = described.get(key)
        if isinstance(val, str) and val:
            return val
        if isinstance(val, dict):
            chosen = val.get(language)
            if chosen is None:
                chosen = next(iter(val.values()), None)
            if isinstance(chosen, str):
                return chosen
        return None

    parts = [p for p in (pick("title"), pick("description")) if p is not None]
    return "\n".join(parts) if parts else None


def restore_schema(resource: dict[str, Any], iceberg: dict[str, Any], last_id: Any) -> None:
    """Join logical descriptions to the snapshot's physical schema in memory."""
    if type(last_id) is not int or not 0 <= last_id <= 2_147_483_647:
        raise FdlError("invalid Iceberg last-column-id")
    seen: set[int] = set()

    def node(fid: Any, raw: Any) -> dict[str, Any]:
        if type(fid) is not int or not 1 <= fid <= last_id or fid in seen:
            raise FdlError(f"invalid or duplicate Iceberg field ID {fid!r}")
        seen.add(fid)
        result: dict[str, Any] = {"fdl:id": fid}
        if isinstance(raw, str):
            if raw.startswith("geometry("):
                raw = "geometry"
            elif raw.startswith("decimal("):
                raw = raw.replace(", ", ",")
            result["fdl:type"] = raw
            return result
        if not isinstance(raw, dict):
            raise FdlError("invalid Iceberg type")
        kind = raw.get("type")
        result["fdl:type"] = kind
        if kind == "struct":
            children = raw.get("fields")
            if not isinstance(children, list) or not children:
                raise FdlError("missing Iceberg struct fields")
            result["fdl:fields"] = [named(field) for field in children]
        elif kind in ("list", "map"):
            for key in (("element",) if kind == "list" else ("key", "value")):
                result["fdl:" + key] = node(raw.get(key + "-id"), raw.get(key))
        else:
            raise FdlError("invalid nested Iceberg type")
        return result

    def named(field: Any) -> dict[str, Any]:
        if not isinstance(field, dict) or not isinstance(field.get("name"), str) or not field["name"]:
            raise FdlError("missing Iceberg field name")
        return {"name": field["name"], **node(field.get("id"), field.get("type"))}

    logical = resource.get("schema")
    fields = logical.get("fields") if isinstance(logical, dict) else None
    columns = iceberg.get("fields")
    if not isinstance(fields, list) or not isinstance(columns, list) or len(fields) != len(columns):
        raise FdlError("Iceberg schema mismatch")
    for field, column in zip(fields, columns):
        physical = named(column)
        if not isinstance(field, dict) or field.get("name") != physical["name"]:
            raise FdlError("Iceberg schema mismatch")
        for key, value in physical.items():
            if key in field and field[key] != value:
                raise FdlError(f"Iceberg schema mismatch for {physical['name']}")
        field.update(physical)
    if resource.get("fdl:lastColumnId", last_id) != last_id:
        raise FdlError("Iceberg last-column-id mismatch")
    resource["fdl:lastColumnId"] = last_id


def schema(resource: dict[str, Any], language: str) -> dict[str, Any]:
    """Build the Iceberg v3 schema JSON dict for a resource."""
    res_schema = resource.get("schema")
    fields_raw = res_schema.get("fields") if isinstance(res_schema, dict) else None
    if not isinstance(fields_raw, list):
        raise FdlError("resource has no schema.fields")

    fields: list[dict[str, Any]] = []
    for f in fields_raw:
        if not isinstance(f, dict):
            raise FdlError("field must be an object")
        name = f.get("name")
        if not isinstance(name, str):
            raise FdlError("field without name")
        fid = f.get("fdl:id")
        if not isinstance(fid, int) or isinstance(fid, bool):
            raise FdlError(f"field {name!r} has no fdl:id")
        try:
            ftype = _field_type(f)
        except FdlError as exc:
            raise FdlError(f"field {name!r}: {exc}") from exc
        field_obj: dict[str, Any] = {
            "id": fid,
            "name": name,
            "required": False,
            "type": ftype,
        }
        doc = _text(f, language)
        if doc is not None:
            field_obj["doc"] = doc
        fields.append(field_obj)

    return {
        "type": "struct",
        "schema-id": 0,
        "fields": fields,
    }


def _field_type(node: dict[str, Any]) -> str | dict[str, Any]:
    """The Iceberg type of a field, or of a node inside a nested one."""

    def child(key: str) -> tuple[int, str | dict[str, Any]]:
        sub = node.get(key)
        if not isinstance(sub, dict):
            raise FdlError(f"no {key}")
        return _field_id(sub), _field_type(sub)

    kind = node.get("fdl:type")
    if not isinstance(kind, str):
        raise FdlError("no fdl:type")
    if kind == "list":
        elem_id, elem_type = child("fdl:element")
        return {
            "type": "list",
            "element-id": elem_id,
            "element": elem_type,
            "element-required": False,
        }
    if kind == "map":
        key_id, key_type = child("fdl:key")
        val_id, val_type = child("fdl:value")
        return {
            "type": "map",
            "key-id": key_id,
            "key": key_type,
            "value-id": val_id,
            "value": val_type,
            "value-required": False,
        }
    if kind == "struct":
        raw_fields = node.get("fdl:fields")
        if not isinstance(raw_fields, list):
            raise FdlError("no fdl:fields")
        struct_fields: list[dict[str, Any]] = []
        for f in raw_fields:
            if not isinstance(f, dict) or not isinstance(f.get("name"), str):
                raise FdlError("struct field without name")
            struct_fields.append(
                {
                    "id": _field_id(f),
                    "name": f["name"],
                    "required": False,
                    "type": _field_type(f),
                }
            )
        return {
            "type": "struct",
            "fields": struct_fields,
        }
    return _primitive(kind)


def _field_id(node: dict[str, Any]) -> int:
    fid = node.get("fdl:id")
    if not isinstance(fid, int) or isinstance(fid, bool):
        raise FdlError("no fdl:id")
    if not (-2_147_483_648 <= fid <= 2_147_483_647):
        raise FdlError(f"field id out of i32 range: {fid}")
    return fid


def _primitive(kind: str) -> str:
    primitives = {
        "boolean": "boolean",
        "int": "int",
        "long": "long",
        "float": "float",
        "double": "double",
        "string": "string",
        "date": "date",
        "time": "time",
        "timestamp": "timestamp",
        "timestamptz": "timestamptz",
        # Preserve the same geometry placeholder convention as Rust:
        # geometry.Geometry.resolve restores `geometry(<crs>)` before leaving staging.
        "binary": "binary",
        "geometry": "binary",
        "uuid": "uuid",
    }
    if kind in primitives:
        return primitives[kind]
    if kind.startswith("decimal(") and kind.endswith(")"):
        inner = kind[len("decimal(") : -1]
        if "," not in inner:
            raise FdlError("bad decimal type")
        p_str, s_str = inner.split(",", 1)
        try:
            p = int(p_str.strip())
            s = int(s_str.strip())
        except ValueError as exc:
            raise FdlError("bad decimal type") from exc
        return f"decimal({p}, {s})"
    raise FdlError(f"unknown column type {kind!r}")


def _highest_field_id(node: Any) -> int:
    best = 0
    if isinstance(node, dict):
        for key in ("id", "element-id", "key-id", "value-id"):
            val = node.get(key)
            if isinstance(val, int) and not isinstance(val, bool):
                best = max(best, val)
        for v in node.values():
            best = max(best, _highest_field_id(v))
    elif isinstance(node, list):
        for v in node:
            best = max(best, _highest_field_id(v))
    return best


def _collect_primitive_fields(schema_dict: dict[str, Any]) -> dict[int, str]:
    """Collect field_id -> primitive Iceberg type string across the schema."""
    out: dict[int, str] = {}

    def walk_type(ftype: Any, fid: int | None = None) -> None:
        if isinstance(ftype, str):
            if fid is not None:
                out[fid] = ftype
            return
        if not isinstance(ftype, dict):
            return
        kind = ftype.get("type")
        if kind == "struct":
            for fld in ftype.get("fields") or []:
                if isinstance(fld, dict):
                    walk_type(fld.get("type"), fld.get("id"))
        elif kind == "list":
            walk_type(ftype.get("element"), ftype.get("element-id"))
        elif kind == "map":
            walk_type(ftype.get("key"), ftype.get("key-id"))
            walk_type(ftype.get("value"), ftype.get("value-id"))

    walk_type(schema_dict)
    return out
