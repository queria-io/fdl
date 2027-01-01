"""`fdl publish`: assign a semver version to a pushed commit and update the version list."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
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
    *,
    on_push: Callable[[], None] | None = None,
) -> Version:
    """Publish on `host`, pushing first under the same lock when requested by the CLI."""
    from fdl import releases, versions

    try:
        parse_uuid(commit_id)
    except ValueError as exc:
        raise FdlError("invalid commit ID") from exc

    def _work() -> Version:
        checks = push_mod.Checks()
        stored = versions.stored_object(host.store, commit_id)
        if on_push is not None and (stored is None or stored[0] != manifest.manifest_name(commit_id)):
            push_mod.push_locked(project, host, commit_id, stored, checks)
            on_push()
            stored = versions.stored_object(host.store, commit_id)
        if stored is None:
            raise FdlError(f"commit {commit_id} is not on host {host.name}; run `fdl push` first")
        path, remote_obj = stored
        encoded = local.distribution(project, commit_id, existing=remote_obj.bytes)
        expected_hash = sha256_bytes(encoded)
        del encoded
        if expected_hash != sha256_bytes(remote_obj.bytes):
            raise FdlError(
                f"commit {commit_id} on host {host.name} differs from the local commit (SHA-256 mismatch)"
            )
        local.recover_catalog(project, host, commit_id)
        local_snap = project.commit_manifest(commit_id)

        def _attempt() -> tuple[Version, dict[str, Any] | None] | None:
            # push_locked verified this exact descriptor and scan under the
            # same lock. Separate invocations and retries must verify anew.
            remote_snap = checks.uploaded or local.remote(
                host, manifest.parse_manifest(remote_obj.bytes), read_keys=checks.read_keys
            )
            if dataset_id(remote_snap.descriptor) != dataset_id(local_snap.descriptor):
                raise FdlError("dataset id mismatch between frozen and distribution manifests")
            if local_snap.get(manifest.KEPT) != remote_snap.get(manifest.KEPT):
                raise FdlError(f"DuckLake recovery record differs from local commit {commit_id}")
            if _tables_to_json(remote_snap.tables) != _tables_to_json(local_snap.tables):
                raise FdlError(f"published Iceberg tables differ from local commit {commit_id}")
            result = _publish_once(
                host, commit_id, path, remote_snap, expected_hash, at_least, checks, remote_obj
            )
            # On conflict, check every object again against the new list.
            checks.read_keys.clear()
            checks.sizes.clear()
            checks.uploaded = None
            checks.confirmed_aliases.clear()
            checks.latest = None
            checks.probed = None
            checks.retrying = True
            return result

        version, new_list = versions.retry_conflicts(_attempt)
        releases.append(host, new_list=new_list)
        releases.sync_latest(host, verified=commit_id)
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
    checks: push_mod.Checks,
    remote_obj: Object,
) -> tuple[Version, dict[str, Any] | None] | None:
    from fdl import releases, versions

    store = host.store

    def _missing() -> list[str]:
        return push_mod.missing(
            host, commit_id, snap, read_keys=checks.read_keys, verified_sizes=checks.sizes,
            confirmed_aliases=checks.confirmed_aliases,
        )

    # The immutable commit has already passed descriptor and table checks.
    # Overlap its remaining reads with the independent history checks. Never
    # carry a pending read across a conditional list write or a retry.
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(_missing) if store.is_s3 else None
        current = releases.current(store, probed=checks.probed, retrying=checks.retrying)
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
        latest_desc = versions.check_writer_identity(
            host, vlist, listed, ds_id, (path, remote_obj), snap.descriptor["name"], verified=checks.latest
        )
        vlist["id"] = ds_id
        missing_keys = pending.result() if pending is not None else _missing()
    if missing_keys:
        shown = "\n  ".join(missing_keys[:10])
        raise FdlError(
            f"{len(missing_keys)} files of commit {commit_id} are missing or incomplete on host "
            f"{host.name}: run `fdl push {commit_id}` again\n  {shown}"
        )

    for existing in listed:
        if existing.commit == commit_id:
            return existing.number, None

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
        # The listing was fetched again. Only reuse a snapshot whose entry
        # (including path, commit and digest) is identical under this lock.
        assert latest_desc is not None
        previous = (
            checks.latest[1] if checks.latest is not None and checks.latest[0] == latest
            else local.remote(host, latest_desc, reuse=snap)
        )
        changes = compare(previous, snap)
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
    return (version, vlist) if written else None
