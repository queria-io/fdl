"""`fdl publish`: assign a semver version to a pushed commit and update the version list."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fdl import local, manifest, push as push_mod, rest
from fdl.diff import Change, Level, compare, level
from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.host import Host, absent
from fdl.manifest import BASE, CATALOG_SCHEMA, RESTORED, catalog_dir, dataset_id
from fdl.project import Project
from fdl.semver import Version
from fdl.uuidv7 import parse_uuid


def publish(
    project: Project,
    host: Host,
    commit_id: str,
    at_least: Level | None = None,
) -> Version:
    """Publish a pushed commit on `host`."""
    from fdl import releases, versions

    try:
        parse_uuid(commit_id)
    except ValueError as exc:
        raise FdlError("invalid commit ID") from exc

    def _work() -> Version:
        stored = versions.stored_object(host.store, commit_id)
        if stored is None:
            raise FdlError(f"commit {commit_id} is not on host {host.name}; run `fdl push` first")
        path, remote_obj = stored
        expected_hash = sha256_bytes(
            local.distribution(project, commit_id, existing=remote_obj.bytes)
        )
        if expected_hash != sha256_bytes(remote_obj.bytes):
            raise FdlError(
                f"commit {commit_id} on host {host.name} differs from the local commit (SHA-256 mismatch)"
            )
        local.recover_catalog(project, host, commit_id)
        snap = project.commit_manifest(commit_id)
        directory = project.commit_dir(commit_id)
        # Only an already listed release can use the legacy inventory. The
        # descriptor of an adopted release must retain its original bytes.
        adopted = not (directory / "catalog").is_dir() or (directory / "published.json").exists()
        version = versions.retry_conflicts(
            lambda: _publish_once(host, commit_id, path, snap, expected_hash, at_least,
                                  remote_obj.bytes if adopted else None)
        )
        releases.append(host)
        releases.sync_latest(host)
        return version

    return host.store.exclusive(_work)


def _verify_catalog(host: Host, commit_id: str, snap: manifest.Snapshot) -> None:
    """Verify both REST routes and scan the Iceberg objects before publication."""
    catalog = rest.Catalog()
    for table in manifest.tables(snap.descriptor):
        catalog.add(manifest.qualified(table["name"]), "", None)

    def verify_listing(item: tuple[str, dict[str, Any]]) -> None:
        key, expected = item
        obj = host.store.read(key)
        if obj is None or local._parse_json(obj.bytes, key) != expected:
            raise FdlError(f"missing or inconsistent Iceberg REST listing at {key}")

    # The scan below reads the table responses. Check only the remaining
    # objects here, replacing the former existence probes with GETs.
    listings = (item for item in catalog.objects(host.store, commit_id)
                if "metadata-location" not in item[1])
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(verify_listing, listings))

    pinned = f"rest/{commit_id}/v1/"

    def fetch(key: str) -> bytes | None:
        obj = host.store.read(key)
        if obj is None:
            return None
        if key.startswith(pinned):
            alias = f"rest/v1/{commit_id}/{key.removeprefix(pinned)}"
            other = host.store.read(alias)
            if other is None or (other.bytes != obj.bytes and
                                 local._parse_json(other.bytes, alias) != local._parse_json(obj.bytes, key)):
                raise FdlError(f"missing or inconsistent Iceberg REST response at {alias}")
        return obj.bytes

    # The local descriptor has already been unpacked. Never let a remote
    # fdl:files inventory substitute for reading the actual Avro/Puffin data.
    remote = local.load(host.url, snap.descriptor, fetch)
    if remote.tables != snap.tables:
        raise FdlError(f"published Iceberg tables differ from local commit {commit_id}")
    for name, files in snap.tables.items():
        for expected, actual in zip(files, remote.tables[name], strict=True):
            # DataFile equality deliberately excludes transient metadata.
            if expected.vector != actual.vector or expected.geometry != actual.geometry:
                raise FdlError(f"published Iceberg vectors or geometry differ for {name}")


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

    return compare(_read(before), _read(after))


diff = diff_host


def _publish_once(
    host: Host,
    commit_id: str,
    path: str,
    snap: manifest.Snapshot,
    hash_hex: str,
    at_least: Level | None,
    adopted: bytes | None,
) -> Version | None:
    from fdl import releases, versions

    store = host.store
    current = releases.current(store)
    ds_id = dataset_id(snap.descriptor)
    if not ds_id:
        raise FdlError("commit manifest has no dataset id")
    if current is not None:
        vlist = versions.parse_list(current.bytes)
        vlist["$schema"] = CATALOG_SCHEMA
        vlist["profile"] = "data-package-catalog"
        if "id" not in vlist:
            vlist["id"] = ds_id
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
    if adopted is not None and any(v.commit == commit_id for v in listed):
        remote = local.remote(host, manifest.parse_manifest(adopted))
        if remote.tables != snap.tables:
            raise FdlError(f"published Iceberg tables differ from local commit {commit_id}")
        missing_keys = push_mod.missing(host, commit_id, snap)
    else:
        _verify_catalog(host, commit_id, snap)
        missing_keys = absent(store, [sf.key() for sf in manifest.all_files(snap)])
    if missing_keys:
        shown = "\n  ".join(missing_keys[:10])
        raise FdlError(
            f"{len(missing_keys)} files of commit {commit_id} are missing or incomplete on host "
            f"{host.name}: run `fdl push {commit_id}` again\n  {shown}"
        )

    for existing in listed:
        if existing.commit == commit_id:
            return existing.number

    if not listed:
        version = versions.FIRST
    else:
        latest = versions.Listed.latest(listed)
        highest = max(v.number for v in listed)
        base = snap.descriptor.get(BASE)
        if base is not None and base != latest.commit:
            raise FdlError(
                f"commit {commit_id} was not made from version {latest.number}, "
                f"the latest one of host {host.name}: make the commit again from that host"
            )
        changes = compare(latest.manifest(host), snap)
        chosen = max(level(changes), at_least or Level.PATCH)
        version = versions.bump(highest, chosen)

    entry: dict[str, Any] = {
        "name": str(version),
        "profile": "data-package",
        "format": "json",
        "mediatype": "application/json",
        "path": path,
        "hash": f"sha256:{hash_hex}",
        "fdl:version": str(version),
        "fdl:commit": commit_id,
        "fdl:catalog": catalog_dir(commit_id),
        "fdl:published": manifest.now_rfc3339(),
    }
    for key in ("created", "fdl:author", "fdl:message", RESTORED):
        if key in snap.descriptor:
            entry[key] = snap.descriptor[key]
    vlist["resources"].append(entry)
    written = versions.write_list(store, current, vlist)
    return version if written else None
