"""Static responses for the read-only, single-level Iceberg REST catalog."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from itertools import groupby, islice
import json
from typing import Any

from fdl.errors import FdlError
from fdl.manifest import qualified
from fdl.project import identifier
from fdl.store import LocalStore, Store


def _config() -> dict[str, Any]:
    return {
        "defaults": {},
        "overrides": {},
        "endpoints": [
            "GET /v1/{prefix}/namespaces",
            "GET /v1/{prefix}/namespaces/{namespace}",
            "GET /v1/{prefix}/namespaces/{namespace}/tables",
            "GET /v1/{prefix}/namespaces/{namespace}/tables/{table}",
        ],
    }


def _listing_key(store: Store, path: str) -> str:
    if isinstance(store, LocalStore):
        return f"{path}/index.html"
    return path


class Catalog:
    """Builder for a commit's static Iceberg REST catalog tree."""

    def __init__(self) -> None:
        self._namespaces: dict[str, dict[str, dict[str, Any]]] = {}

    def add(self, name: str, location: str, metadata: dict[str, Any] | None) -> None:
        if "." not in name:
            raise FdlError("missing namespace")
        schema, table = name.split(".", 1)
        if not (identifier(schema) and identifier(table)):
            raise FdlError(f"invalid catalog name {name!r}")
        response = {
            "metadata-location": location,
            "metadata": metadata,
            "config": {},
        }
        tables = self._namespaces.setdefault(schema, {})
        if table in tables:
            raise FdlError(f"duplicate table {name}")
        tables[table] = response

    def responses(self, listing_fn) -> list[tuple[str, dict[str, Any]]]:
        """Return (relative_path, json_value) ordered leaves-first, config last."""
        objects: list[tuple[str, dict[str, Any]]] = []
        listings: list[tuple[str, dict[str, Any]]] = []
        namespaces: list[list[str]] = []
        for ns in sorted(self._namespaces):
            tables = self._namespaces[ns]
            dir_key = f"namespaces/{ns}"
            identifiers: list[dict[str, Any]] = []
            for table_name in sorted(tables):
                objects.append((f"{dir_key}/tables/{table_name}", tables[table_name]))
                identifiers.append({"namespace": [ns], "name": table_name})
            listings.append((listing_fn(f"{dir_key}/tables"), {"identifiers": identifiers}))
            listings.append((listing_fn(dir_key), {"namespace": [ns], "properties": {}}))
            namespaces.append([ns])
        objects.extend(listings)
        objects.append((listing_fn("namespaces"), {"namespaces": namespaces}))
        objects.append(("config", _config()))
        return objects

    def objects(self, store: Store, commit_id: str) -> list[tuple[str, dict[str, Any]]]:
        """Materialize only the selected immutable table catalog."""
        if not self._namespaces:
            return []
        return [
            (f"rest/{commit_id}/v1/{path}", value)
            for path, value in self.responses(lambda p: _listing_key(store, p))
        ]

    def write(self, store: Store, commit_id: str) -> None:
        def _create(item: tuple[str, dict[str, Any]]) -> None:
            key, value = item
            data = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            if not store.create(key, data):
                existing = store.read(key)
                if existing is None:
                    raise FdlError(f"missing {key} after conditional write")
                if json.loads(existing.bytes.decode("utf-8")) != value:
                    raise FdlError(f"conflicting catalog response at {key}")

        objects = self.objects(store, commit_id)
        if not store.is_s3:
            for item in objects:
                _create(item)
            return

        def stage(item: tuple[str, dict[str, Any]]) -> str:
            # responses() emits all tables first. Namespace properties and
            # table listings can then be written together across namespaces.
            _, value = item
            if "metadata-location" in value:
                return "tables"
            if "identifiers" in value or "namespace" in value:
                return "namespace"
            return "namespaces" if "namespaces" in value else "config"

        with ThreadPoolExecutor(max_workers=8) as pool:
            for _, siblings in groupby(objects, key=stage):
                # Limit queued futures without crossing a publication barrier.
                while batch := list(islice(siblings, 32)):
                    list(pool.map(_create, batch))


def keys(store: Store, commit_id: str, resources: list[dict[str, Any]]) -> list[str]:
    """Return the keys that Catalog.write creates for a commit."""
    catalog = Catalog()
    for res in resources:
        name = res.get("name")
        if not isinstance(name, str):
            raise FdlError("resource without name")
        catalog.add(qualified(name), "", None)
    return [k for k, _ in catalog.objects(store, commit_id)]
