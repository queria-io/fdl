"""Static responses for the read-only, single-level Iceberg REST catalog."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from itertools import groupby, islice
import json
from typing import Any

from fdl.errors import FdlError
from fdl.manifest import qualified
from fdl.project import SOURCE, identifier
from fdl.store import CatalogWrites, LocalStore, Store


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


def _latest_config(commit_id: str) -> dict[str, Any]:
    resp = _config()
    resp["overrides"]["prefix"] = commit_id
    return resp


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
        """Return all host keys for both pinned (`rest/<id>/v1/...`) and latest (`rest/v1/<id>/...`)."""
        out: list[tuple[str, dict[str, Any]]] = []
        for path, value in self.responses(lambda p: _listing_key(store, p)):
            if path != "config":
                out.append((f"rest/v1/{commit_id}/{path}", value))
            out.append((f"rest/{commit_id}/v1/{path}", value))
        return out

    def write(
        self, store: Store, commit_id: str, *,
        verify: dict[str, CatalogWrites] | None = None,
        listings: CatalogWrites | None = None,
    ) -> None:
        def _create(item: tuple[str, dict[str, Any], bytes]) -> None:
            key, value, data = item
            uploads = verify.get(key) if verify else None
            if listings and "metadata-location" not in value:
                uploads = listings
            created = uploads.create(key, data) if uploads else store.create(key, data)
            if not created:
                existing = store.read(key)
                if existing is None:
                    raise FdlError(f"missing {key} after conditional write")
                if json.loads(existing.bytes.decode("utf-8")) != value:
                    raise FdlError(f"conflicting catalog response at {key}")

        def _encoded():
            # The two adjacent paths for each response share one body.
            previous = None
            for key, value in self.objects(store, commit_id):
                if value is not previous:
                    data = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                    previous = value
                yield key, value, data

        if not store.is_s3:
            for item in _encoded():
                _create(item)
            return

        def _stage(item: tuple[str, dict[str, Any], bytes]) -> str:
            # A namespace's properties and its table list are independent.
            # Group them across namespaces after all table responses succeed.
            _, value, _ = item
            if "metadata-location" in value:
                return "tables"
            if "identifiers" in value or "namespace" in value:
                return "namespace"
            return "namespaces" if "namespaces" in value else "config"

        with ThreadPoolExecutor(max_workers=16) as pool:
            for _, siblings in groupby(_encoded(), key=_stage):
                # Bound the number of serialized bodies queued for a large catalog.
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


def _latest_commit(store: Store) -> str:
    from fdl import versions

    obj = store.read(SOURCE)
    if obj is None:
        raise FdlError("missing version list")
    return versions.latest_commit(json.loads(obj.bytes.decode("utf-8")))


def sync_latest(store: Store, *, verified: str | None = None) -> bool:
    """Point `rest/v1/config` at the latest version. False means retry."""
    key = "rest/v1/config"
    current = store.read(key)
    commit_id = _latest_commit(store)
    namespaces = _listing_key(store, f"rest/v1/{commit_id}/namespaces")
    if commit_id != verified and not store.exists(namespaces):
        raise FdlError(
            f"missing catalog for the latest commit {commit_id}; "
            f"run fdl push {commit_id} and try again"
        )
    data = json.dumps(_latest_config(commit_id), separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    if current is not None:
        if current.bytes == data:
            return True
        written = store.replace(key, data, current.etag)
    else:
        written = store.create(key, data)
    return written and _latest_commit(store) == commit_id
