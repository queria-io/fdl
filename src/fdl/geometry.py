"""Preserve Parquet geometry types across the Iceberg serialization boundary."""

from __future__ import annotations

from collections.abc import Callable
import copy
import io
import json
from pathlib import Path
import struct
from typing import Any

import fastavro
import pyarrow.parquet as pq

from fdl.errors import FdlError
from fdl.manifest import DataFile
from fdl.store import LocalStore, S3Store, Store, check_key

_AVRO_MAP_SCHEMA = fastavro.parse_schema({"type": "map", "values": "bytes"})


def _footer(store: Store, key: str, size: int) -> bytes:
    """Read only the Parquet Thrift footer bytes from local disk or S3.

    A DuckLake catalog names the type but omits the coordinate reference system.
    Only the footer is needed, even when a file lives exclusively on the host.
    """
    check_key(key)
    if size < 8:
        raise FdlError("truncated Parquet footer")
    end = size - 8

    if isinstance(store, LocalStore):
        try:
            with (store.root / key).open("rb") as f:
                f.seek(end)
                tail = f.read(8)
                if len(tail) != 8 or tail[4:8] != b"PAR1":
                    raise FdlError("invalid Parquet footer magic")
                length = struct.unpack("<I", tail[:4])[0]
                start = end - length
                if start < 0:
                    raise FdlError("invalid footer length")
                f.seek(start)
                data = f.read(length)
                if len(data) != length:
                    raise FdlError("truncated Parquet footer")
                return data
        except OSError as exc:
            raise FdlError(f"cannot read Parquet footer of {key}: {exc}") from exc

    if isinstance(store, S3Store):
        full = store.full_key(key)
        tail_resp = store.retry_s3(
            lambda: store.client.get_object(
                Bucket=store.bucket,
                Key=full,
                Range=f"bytes={end}-{size - 1}",
            )
        )
        tail = tail_resp["Body"].read()
        if len(tail) != 8 or tail[4:8] != b"PAR1":
            raise FdlError("invalid Parquet footer magic")
        length = struct.unpack("<I", tail[:4])[0]
        start = end - length
        if start < 0:
            raise FdlError("invalid footer length")
        if length == 0:
            return b""
        data_resp = store.retry_s3(
            lambda: store.client.get_object(
                Bucket=store.bucket,
                Key=full,
                Range=f"bytes={start}-{end - 1}",
            )
        )
        data = data_resp["Body"].read()
        if len(data) != length:
            raise FdlError("truncated Parquet footer")
        return data

    raise FdlError(f"unsupported store type: {type(store).__name__}")


def crs_name(crs: str | None) -> str:
    """Normalize a Parquet GEOMETRY CRS string or PROJJSON document to `AUTHORITY:CODE`."""
    if crs is None:
        return "OGC:CRS84"
    if crs.lstrip().startswith("{"):
        try:
            proj = json.loads(crs)
        except json.JSONDecodeError as exc:
            raise FdlError(f"invalid CRS PROJJSON: {exc}") from exc
        if not isinstance(proj, dict):
            raise FdlError("missing CRS authority")
        id_obj = proj.get("id")
        if not isinstance(id_obj, dict):
            raise FdlError("missing CRS authority")
        authority = id_obj.get("authority")
        if not isinstance(authority, str):
            raise FdlError("missing CRS authority")
        code_val = id_obj.get("code")
        if isinstance(code_val, str):
            code = code_val
        elif isinstance(code_val, (int, float)) and not isinstance(code_val, bool):
            code = str(code_val)
        else:
            raise FdlError("missing CRS code")
        name = f"{authority}:{code}"
    else:
        name = crs

    if ":" not in name:
        raise FdlError(f"unsupported CRS {name!r}")
    a, b = name.split(":", 1)
    if not a or not b or not all(
        c.isascii() and (c.isalnum() or c in ":_-.") for c in name
    ):
        raise FdlError(f"unsupported CRS {name!r}")
    return name


def _decode_geometry_fields(
    footer_bytes: bytes,
    key: str,
    ids: set[int],
) -> dict[int, str]:
    """Decode Parquet schema from footer bytes and extract geometry CRS by field ID."""
    fake_parquet = (
        b"PAR1" + footer_bytes + struct.pack("<I", len(footer_bytes)) + b"PAR1"
    )
    try:
        meta = pq.read_metadata(io.BytesIO(fake_parquet))
    except Exception as exc:
        raise FdlError(f"cannot decode Parquet schema of {key}: {exc}") from exc

    arrow_schema = meta.schema.to_arrow_schema()
    top_columns = {}
    for i in range(len(meta.schema)):
        col = meta.schema.column(i)
        if "." not in col.path:
            top_columns[col.path] = col

    found: dict[int, str] = {}
    for afield in arrow_schema:
        raw_id = (afield.metadata or {}).get(b"PARQUET:field_id")
        if raw_id is None:
            continue
        try:
            fid = int(raw_id.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        if fid not in ids:
            continue
        col = top_columns.get(afield.name)
        if col is None or col.logical_type.type != "GEOMETRY":
            raise FdlError(f"{key}: {afield.name} lacks a Parquet GEOMETRY annotation")
        try:
            lt_info = json.loads(col.logical_type.to_json())
        except json.JSONDecodeError as exc:
            raise FdlError(f"{key}: {afield.name}: invalid logical type JSON: {exc}") from exc
        raw_crs = lt_info.get("crs")
        crs_arg = raw_crs if isinstance(raw_crs, str) and raw_crs else None
        try:
            resolved_crs = crs_name(crs_arg)
        except FdlError as exc:
            raise FdlError(f"{key}: {afield.name}: {exc}") from exc
        found[fid] = f"geometry({resolved_crs})"
    return found


class Geometry:
    """The Iceberg schema as written to the table metadata and the manifests."""

    def __init__(self, schema: dict[str, Any]) -> None:
        self.schema = schema

    @classmethod
    def resolve(
        cls,
        schema: dict[str, Any],
        resource: dict[str, Any],
        store: Callable[[str], Store],
        files: list[DataFile],
    ) -> Geometry:
        """Resolve geometry column CRS types from Parquet footers into an Iceberg schema."""
        res_schema = resource.get("schema")
        fields = res_schema.get("fields") if isinstance(res_schema, dict) else None
        if not isinstance(fields, list):
            raise FdlError("missing fields")

        ids: list[int] = []
        for f in fields:
            if isinstance(f, dict) and f.get("fdl:type") == "geometry":
                fid = f.get("fdl:id")
                if not isinstance(fid, int) or isinstance(fid, bool):
                    raise FdlError("missing geometry field ID")
                ids.append(fid)
        id_set = set(ids)

        types: dict[int, str] = {}
        if ids:
            for file in files:
                key = file.file.path
                inp = store(key)
                found: dict[int, str] = {}
                if (
                    isinstance(inp, LocalStore)
                    and not (inp.root / key).exists()
                    and file.geometry is not None
                ):
                    for fid, kind in file.geometry.items():
                        if fid in id_set:
                            found[fid] = kind
                else:
                    try:
                        footer_bytes = _footer(inp, key, file.file.require_bytes())
                    except FdlError as exc:
                        raise FdlError(f"reading footer of {key}: {exc}") from exc
                    found = _decode_geometry_fields(footer_bytes, key, id_set)

                for fid, kind in found.items():
                    old = types.get(fid)
                    if old is not None and old != kind:
                        raise FdlError(
                            f"{key}: conflicting CRS for field {fid}: {old} and {kind}"
                        )
                    types[fid] = kind

        for fid in ids:
            # No file names a CRS in a table without rows, so it gets the default of Iceberg.
            if not files:
                types[fid] = f"geometry({crs_name(None)})"
            if fid not in types:
                raise FdlError(
                    f"cannot determine CRS for geometry field ID {fid} from Parquet"
                )

        # Start from the original schema so IDs still match the files after a
        # column drop and inside nested columns.
        table = copy.deepcopy(schema)
        iceberg_fields = table.get("fields")
        if not isinstance(iceberg_fields, list):
            raise FdlError("missing Iceberg fields")
        for field in iceberg_fields:
            fid = field.get("id")
            if not isinstance(fid, int) or isinstance(fid, bool):
                raise FdlError("missing field ID")
            if fid in types:
                kind = types.pop(fid)
                if field.get("type") != "binary":
                    raise FdlError("unexpected geometry placeholder")
                field["type"] = kind

        if types:
            raise FdlError("missing geometry fields in Iceberg schema")
        return cls(table)

    def apply(self, metadata: dict[str, Any], last_id: int) -> None:
        """Install the resolved schema and last-column-id into table metadata."""
        metadata["schemas"][0] = self.schema
        metadata["last-column-id"] = last_id

    def patch_manifest(self, path: str | Path) -> int:
        """Replace the Iceberg table schema in an Avro manifest container header.

        The Avro object container starts with magic and a map of bytes. Only
        change the Iceberg table schema in that map. Keep the Avro record schema,
        sync marker, compressed blocks and all file entries intact.

        Returns the new byte length of the manifest file.
        """
        target = Path(path)
        data = target.read_bytes()
        output = replace_schema(data, self.schema)
        target.write_bytes(output)
        return len(output)


def replace_schema(data: bytes, schema: dict[str, Any]) -> bytes:
    """Replace the `schema` metadata entry in an Avro object container header."""
    if not data.startswith(b"Obj\x01"):
        raise FdlError("invalid Avro manifest")
    stream = io.BytesIO(data[4:])
    try:
        header = fastavro.schemaless_reader(stream, _AVRO_MAP_SCHEMA)
    except Exception as exc:
        raise FdlError(f"invalid Avro header: {exc}") from exc
    if not isinstance(header, dict):
        raise FdlError("invalid Avro header")
    if "schema" not in header or not isinstance(header["schema"], bytes):
        raise FdlError("missing Iceberg schema in manifest")
    rest = stream.read()
    header["schema"] = json.dumps(schema, separators=(",", ":")).encode("utf-8")
    out = io.BytesIO()
    out.write(b"Obj\x01")
    fastavro.schemaless_writer(out, _AVRO_MAP_SCHEMA, header)
    out.write(rest)
    return out.getvalue()
