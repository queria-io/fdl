"""`fdl publish`: assign a semver version to a pushed commit and update the version list."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fdl import fetch, local, manifest, rest
from fdl.diff import Change, Level, compare, level
from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.host import Host, absent, check_inputs
from fdl.manifest import BASE, CATALOG_SCHEMA, dataset_id
from fdl.project import Project
from fdl.semver import Version
from fdl.store import Object
from fdl.uuidv7 import parse_uuid


def publish(
    project: Project,
    host: Host,
    commit_id: str,
    at_least: Level | None = None,
    *, _migration: Object | None = None,
) -> Version:
    """Publish a pushed commit on `host`."""
    from fdl import versions

    try:
        parse_uuid(commit_id)
    except ValueError as exc:
        raise FdlError("invalid commit ID") from exc

    frozen = local.distribution(project, commit_id)
    check_inputs(host, manifest.parse_manifest(frozen))
    expected_hash = sha256_bytes(frozen)

    def _work() -> Version:
        stored = versions.stored_object(host.store, commit_id)
        if stored is None:
            raise FdlError(f"commit {commit_id} is not on host {host.name}; run `fdl push` first")
        path, remote_obj = stored
        if expected_hash != sha256_bytes(remote_obj.bytes):
            raise FdlError(
                f"commit {commit_id} on host {host.name} differs from the local commit (SHA-256 mismatch)"
            )
        local.recover_catalog(project, host, commit_id)
        remote_snap = local.remote(host, manifest.parse_manifest(remote_obj.bytes))
        local_snap = project.commit_manifest(commit_id)
        if dataset_id(remote_snap.descriptor) != dataset_id(local_snap.descriptor):
            raise FdlError("dataset id mismatch between frozen and distribution manifests")
        if fetch.recovery(local_snap) != fetch.recovery(remote_snap):
            raise FdlError(f"Writer recovery record differs from local commit {commit_id}")
        _verify_catalog(host, commit_id, local_snap, remote_snap)
        from fdl import resource_index
        resource_index.verify_published(remote_snap, host.store)

        version = versions.retry_conflicts(
            lambda: _publish_once(host, commit_id, path, remote_snap, expected_hash, at_least, remote_obj, _migration)
        )
        return version

    return _work() if _migration is not None else host.store.exclusive(_work)


def _verify_catalog(
    host: Host, commit_id: str, frozen: manifest.Snapshot, remote: manifest.Snapshot
) -> None:
    """Complete the table scan with transient metadata and fixed REST listings."""
    # The public descriptor omits physical IDs and types. Compare the schemas
    # reconstructed from each catalog, even for a table without data files.
    def schemas(snap: manifest.Snapshot) -> dict[str, Any]:
        return {
            t["name"]: (t["schema"], t["fdl:lastColumnId"])
            for t in manifest.tables(snap.descriptor)
        }

    if schemas(remote) != schemas(frozen):
        raise FdlError(f"published Iceberg schemas differ from local commit {commit_id}")
    if remote.tables != frozen.tables:
        raise FdlError(f"published Iceberg tables differ from local commit {commit_id}")
    for name, files in frozen.tables.items():
        for expected, actual in zip(files, remote.tables[name], strict=True):
            # Equality excludes transient geometry and deletion-vector bytes.
            if expected.vector != actual.vector or expected.geometry != actual.geometry:
                raise FdlError(f"published Iceberg vectors or geometry differ for {name}")

    verify_listings(host, commit_id, frozen.descriptor)


def verify_listings(host: Host, commit_id: str, descriptor: dict[str, Any]) -> None:
    """Check the fixed REST catalog's config, namespaces and table listings."""
    catalog = rest.Catalog()
    for table in manifest.tables(descriptor):
        catalog.add(manifest.qualified(table["name"]), "", None)

    def verify_listing(item: tuple[str, dict[str, Any]]) -> None:
        key, expected = item
        obj = host.store.read(key)
        if obj is None or local._parse_json(obj.bytes, key) != expected:
            raise FdlError(f"missing or inconsistent Iceberg REST listing at {key}")

    # local.remote already validated each table response against its metadata.
    listings = (item for item in catalog.objects(host.store, commit_id)
                if "metadata-location" not in item[1])
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(verify_listing, listings))


def diff_host(project: Project, host: Host, before: str, after: str) -> list[Change]:
    """Compare two versions on a host (or local commit IDs)."""
    from fdl import versions

    listed = versions.version_list(host)

    def _read(name: str) -> manifest.Snapshot:
        try:
            ver = versions.Listed.find(listed, name)
        except FdlError as find_err:
            try:
                parse_uuid(name)
            except ValueError:
                raise find_err from None
            return project.commit_manifest(name)
        return ver.manifest(host)

    from fdl import catalog_ddl

    a, b = _read(before), _read(after)
    return compare(a, b) + catalog_ddl.changes(
        catalog_ddl.frozen(project, a, host), catalog_ddl.frozen(project, b, host)
    )


diff = diff_host


def _publish_once(
    host: Host,
    commit_id: str,
    path: str,
    snap: manifest.Snapshot,
    hash_hex: str,
    at_least: Level | None,
    remote_obj: Object,
    migration: Object | None = None,
) -> Version | None:
    from fdl import releases, versions

    store = host.store
    current, pending = (migration, None) if migration is not None else releases.publication_state(store)
    ds_id = dataset_id(snap.descriptor)
    if not ds_id:
        raise FdlError("commit manifest has no dataset id")
    if current is not None:
        vlist = versions.parse_list(current.bytes)
        vlist["$schema"] = CATALOG_SCHEMA
        vlist["profile"] = "data-package-catalog"
    else:
        vlist = {
            "$schema": CATALOG_SCHEMA,
            "profile": "data-package-catalog",
            "id": ds_id,
            "name": snap.descriptor.get("name", "dataset"),
            "resources": [],
        }

    listed = versions.Listed.read(vlist)
    versions.check_expired(listed, snap.descriptor.get("fdl:commit"))
    latest_desc = None if migration is not None else versions.check_writer_identity(host, vlist, listed, ds_id, (path, remote_obj), snap.descriptor["name"])
    vlist["id"] = ds_id
    missing_keys = absent(store, [sf.key() for sf in manifest.all_files(snap)])
    if missing_keys:
        shown = "\n  ".join(missing_keys[:10])
        raise FdlError(
            f"{len(missing_keys)} files of commit {commit_id} are missing or incomplete on host "
            f"{host.name}: run `fdl push {commit_id}` again\n  {shown}"
        )

    for existing in listed:
        if existing.commit == commit_id:
            if pending:
                raise FdlError("another gateway release is pending")
            if store.is_gateway and current and existing == versions.Listed.latest(listed):
                # The previous index PUT may have succeeded before its registration
                # failed. Re-submit exactly the same bytes with the observed ETag.
                if not store.replace("datapackage.json", current.bytes, current.etag):
                    return None
            return existing.number

    if migration is not None:
        version = versions.bump(max(v.number for v in listed), Level.MAJOR)
    elif not listed:
        version = versions.FIRST_MINOR if at_least == Level.MINOR else versions.FIRST
    else:
        latest = versions.Listed.latest(listed)
        highest = max(v.number for v in listed)
        base = snap.descriptor.get(BASE)
        if base is not None and base != latest.commit:
            raise FdlError(
                f"commit {commit_id} was not made from version {latest.number}, "
                f"the latest one of host {host.name}: make the commit again from that host"
            )
        assert latest_desc is not None
        changes = compare(local.remote(host, latest_desc), snap)
        # Keep the breaking-change classification in diff and status. Only
        # the automatic version increment is capped during development.
        automatic = level(changes)
        if highest.major == 0:
            automatic = min(automatic, Level.MINOR)
        chosen = max(automatic, at_least or Level.PATCH)
        version = versions.bump(highest, chosen)

    if not version.is_portable():
        raise FdlError("version exceeds the portable numeric range")
    entry: dict[str, Any] = {
        "name": str(version),
        "profile": "data-package",
        "format": "json",
        "mediatype": "application/json",
        "path": path,
        "hash": f"sha256:{hash_hex}",
        "fdl:commit": commit_id,
        "fdl:published": manifest.now_rfc3339(),
    }
    if pending:
        # Reuse the original publication timestamp, never a different version,
        # descriptor hash or commit. Listed.read checks the timestamp below.
        entry["fdl:published"] = pending.get("fdl:published")
        if pending != entry:
            raise FdlError("gateway reservation differs: retry the original commit and version flags")
    else:
        releases.reserve(store, version, entry, listed)
    vlist["resources"].append(entry)
    versions.Listed.read(vlist)
    written = versions.write_list(store, current, vlist)
    if not written and migration is not None:
        raise FdlError("index changed during migration; verify history before repair")
    return version if written else None
