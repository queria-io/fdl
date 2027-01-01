"""Reuse immutable Iceberg tables selected by the pinned REST catalog."""

from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID

from fdl import local, manifest, table
from fdl.errors import FdlError
from fdl.host import Host
from fdl.project import identifier


def eligible(resource: dict[str, Any], files: list[manifest.DataFile]) -> bool:
    # Geometry and deletion vectors require separate equality checks. A
    # size-only data reference cannot establish an immutable identity.
    return all(
        re.fullmatch(r"sha256:[0-9a-f]{64}", f.file.hash or "") and not f.deletes and not f.geometry
        for f in files
    ) and not any(
        col.get("fdl:type") == "geometry" for col in resource["schema"]["fields"]
    )


def matches(
    doc: dict[str, Any], table_uuid: UUID, resource: dict[str, Any], language: str,
    files: list[manifest.DataFile],
) -> bool:
    schema = table.schema(resource, language)
    last = resource.get("fdl:lastColumnId")
    highest = table._highest_field_id(schema)
    if type(last) is int:
        highest = max(highest, last)
    props: dict[str, Any] = {}
    comment = table._text(resource, language)
    if comment is not None:
        props["comment"] = comment
    local.annotate({"properties": props}, files)
    return (
        doc.get("table-uuid") == str(table_uuid)
        and doc.get("schemas") == [schema]
        and doc.get("properties") == props
        and doc.get("last-column-id") == highest
    )


def response_key(cid: str, name: str, *, alias: bool = False) -> str:
    ns, ident = manifest.qualified(name).split(".", 1)
    if not identifier(ns) or not identifier(ident):
        raise FdlError(f"invalid table name {name}")
    root = f"rest/v1/{cid}" if alias else f"rest/{cid}/v1"
    return f"{root}/namespaces/{ns}/tables/{ident}"


def existing_table(host: Host, cid: str, name: str) -> tuple[str, int] | None:
    """Recover the original binding on repeat push, including a missing REST leaf."""
    for alias in (False, True):
        key = response_key(cid, name, alias=alias)
        obj = host.store.read(key)
        if obj is None:
            continue
        try:
            value = json.loads(obj.bytes)
            location = value["metadata"]["location"]
            result = local.table_location(host.url, cid, name, location)
            if value["metadata-location"] != location + "/metadata/v1.metadata.json":
                raise FdlError(f"inconsistent Iceberg REST response at {key}")
            return result
        except (KeyError, TypeError, ValueError) as exc:
            raise FdlError(f"invalid REST response at {key}") from exc
    return None
