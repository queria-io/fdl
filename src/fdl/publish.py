"""`fdl publish`: assign a semver version to a pushed commit and update the version list."""

from __future__ import annotations

from typing import Any

from fdl import local, manifest, push as push_mod
from fdl.diff import Change, Level, compare, level
from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.host import Host
from fdl.manifest import BASE, CATALOG_SCHEMA, RESTORED, dataset_id
from fdl.project import Project
from fdl.semver import Version
from fdl.store import Object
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
        remote_snap = local.remote(host, manifest.parse_manifest(remote_obj.bytes))
        local_snap = project.commit_manifest(commit_id)
        if dataset_id(remote_snap.descriptor) != dataset_id(local_snap.descriptor):
            raise FdlError("dataset id mismatch between frozen and distribution manifests")
        if local_snap.get(manifest.KEPT) != remote_snap.get(manifest.KEPT):
            raise FdlError(f"DuckLake recovery record differs from local commit {commit_id}")
        if _tables_to_json(remote_snap.tables) != _tables_to_json(local_snap.tables):
            raise FdlError(f"published Iceberg tables differ from local commit {commit_id}")

        version = versions.retry_conflicts(
            lambda: _publish_once(host, commit_id, path, remote_snap, expected_hash, at_least, remote_obj)
        )
        releases.append(host)
        releases.sync_latest(host)
        return version

    return host.store.exclusive(_work)


def _tables_to_json(tables: manifest.Tables) -> dict[str, list[dict[str, Any]]]:
    return {name: [f.to_dict() for f in files] for name, files in tables.items()}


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
    remote_obj: Object,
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
    latest_desc = versions.check_writer_identity(host, vlist, listed, ds_id, (path, remote_obj), snap.descriptor["name"])
    vlist["id"] = ds_id
    missing_keys = push_mod.missing(host, commit_id, snap)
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

    entry: dict[str, Any] = {
        "name": str(version),
        "profile": "data-package",
        "format": "json",
        "mediatype": "application/json",
        "path": path,
        "hash": f"sha256:{hash_hex}",
        "fdl:version": str(version),
        "fdl:commit": commit_id,
        "fdl:published": manifest.now_rfc3339(),
    }
    for key in ("created", "fdl:author", "fdl:message", RESTORED):
        if key in snap.descriptor:
            entry[key] = snap.descriptor[key]
    vlist["resources"].append(entry)
    written = versions.write_list(store, current, vlist)
    return version if written else None
