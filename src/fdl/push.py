"""`fdl push`: upload a commit to a host and materialize Iceberg metadata."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fdl import local, manifest, rest, shared, table as table_mod
from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.host import Host, absent, place
from fdl.manifest import StoredFile, catalog_dir, dataset_id, default_language, manifest_name
from fdl.project import Project
from fdl.store import CatalogWrites, Object, S3Store, Store, check_key
from fdl.uuidv7 import parse_uuid, uuid5

if TYPE_CHECKING:
    from fdl.versions import Listed


@dataclass
class Checks:
    """Evidence from a single writer lock, valid only on the first attempt."""

    read_keys: set[str] = field(default_factory=set)
    sizes: dict[str, int] = field(default_factory=dict)
    uploaded: manifest.Snapshot | None = None
    confirmed_aliases: set[str] = field(default_factory=set)
    probed: Object | None = None
    latest: tuple[Listed, manifest.Snapshot] | None = None


def push(project: Project, host: Host, commit_id: str) -> None:
    """Push `commit_id` to `host` under an exclusive host lock."""
    from fdl import versions

    def _work() -> None:
        # Validate before turning an untrusted command-line argument into a key.
        try:
            manifest.commit_ms(commit_id)
        except FdlError as exc:
            raise FdlError(f"invalid commit ID: {exc}") from exc
        push_locked(project, host, commit_id, versions.stored_object(host.store, commit_id))

    host.store.exclusive(_work)


def push_locked(
    project: Project,
    host: Host,
    commit_id: str,
    existing_pair: tuple[str, Object] | None,
    checks: Checks | None = None,
) -> None:
    """Push under the caller's writer lock, optionally recording read-back checks."""
    from fdl import assets, documents, fetch, profile, releases, versions

    verified_sizes = checks.sizes if checks is not None else None
    sequence = manifest.commit_ms(commit_id)
    target = manifest_name(commit_id)
    existing = existing_pair[1] if existing_pair is not None else None
    bytes_to_write = local.distribution(
        project, commit_id, existing=existing.bytes if existing is not None else None
    )

    def _verify(remote_bytes: bytes) -> None:
        if sha256_bytes(remote_bytes) != sha256_bytes(bytes_to_write):
            raise FdlError(f"commit {commit_id} on host {host.name} differs from the local commit")

    if existing is not None:
        _verify(existing.bytes)

    current_list = releases.current(host.store)
    if checks is not None and os.environ.get("FDL_LIST_RELEASES") != "1":
        checks.probed = current_list
    index = versions.parse_list(current_list.bytes) if current_list is not None else {}
    listed = versions.Listed.read(index) if current_list is not None else []
    if listed:
        versions.check_expired(listed, commit_id)

    local.recover_catalog(project, host, commit_id)
    snap = project.commit_manifest(commit_id)
    did = dataset_id(snap.descriptor)
    if not did:
        raise FdlError("missing dataset id")
    distribution = manifest.parse_manifest(bytes_to_write)
    if dataset_id(distribution) != did:
        raise FdlError("dataset id mismatch between frozen and distribution manifests")
    latest_desc = versions.check_writer_identity(host, index, listed, did, existing_pair)
    ns = parse_uuid(did)
    resources = manifest.tables(snap.descriptor)
    previous = None
    sharing = os.environ.get("FDL_SHARE_ICEBERG") == "1" and not any(
        "fdl:files" in r for r in manifest.tables(distribution)
    )

    if existing is not None:
        checked = manifest.hashes(snap)
    else:
        latest = versions.Listed.latest(listed) if listed else None
        checked = {}
        if latest:
            assert latest_desc is not None
            previous = local.remote(host, latest_desc)
            checked = manifest.hashes(previous)
            if checks is not None:
                checks.latest = (latest, previous)
        parent_id = snap.descriptor.get("fdl:parent")
        # A legacy listing can point to a different object for the same ID.
        if isinstance(parent_id, str) and not (
            latest and latest.commit == parent_id and latest.path == manifest_name(parent_id)
        ):
            parent_desc = fetch.pushed_manifest(host, parent_id)
            if parent_desc is not None:
                checked.update(manifest.hashes(local.remote(host, parent_desc)))
        checked.update(host.already_read(project))

    entries: list[tuple[StoredFile, Path]] = []
    for res in resources:
        prof = res.get(manifest.PROFILE)
        prof_path = prof.get("path") if isinstance(prof, dict) else None
        for sf in manifest.table_files(snap.tables, res):
            lp = (
                profile.local(project, sf.path)
                if sf.path == prof_path
                else project.root / sf.path
            )
            entries.append((sf, lp))

    local_assets = assets.local(project)
    listed_assets = manifest.assets(snap.descriptor)
    asset_paths = {a.get("path") for a in listed_assets}
    doc_entries = [
        (
            sf,
            local_assets[sf.path]
            if (sf.path in local_assets and sf.path in asset_paths)
            else documents.local(project, sf.path),
        )
        for sf in manifest.document_files(snap.descriptor)
    ]
    kept = manifest.catalog_file(snap.descriptor)
    if kept is not None:
        doc_entries.append((kept, fetch.local(project, kept.path)))
    # Independent objects can share one bounded pool. Keep the checks for
    # distinct references even when a document also occurs in a table.
    _place_all(host, entries, doc_entries, checked, verified_sizes)

    # A new S3 catalog uses conditional creation throughout. A partial tree
    # left by an interrupted push is verified on conflict and never replaced.
    create_first = existing is None and host.store.is_s3
    uploads = (
        CatalogWrites(host.store)
        if create_first and isinstance(host.store, S3Store)
        and os.environ.get("FDL_VERIFY_CATALOG_PUT") == "1"
        else None
    )
    write_catalog = create_first or _needs_write(
        host.store, [(k, None) for k in rest.keys(host.store, commit_id, resources)], existing is None
    )
    language = default_language(snap.descriptor)

    verify_rest: dict[str, CatalogWrites] = {}

    def _write_one(res: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
        name = res.get("name")
        if not isinstance(name, str):
            raise FdlError("resource without name")
        qual = manifest.qualified(name)
        t_uuid = uuid5(ns, qual)
        tbl_key = f"{catalog_dir(commit_id)}{qual}"
        files = manifest.scan(snap.tables, name)
        stamp = sequence
        bound = shared.existing_table(host, commit_id, qual) if existing is not None else None
        if bound is not None:
            tbl_key, stamp = bound
        elif existing is not None:
            # Neither REST copy survived. Only a private table that still
            # exists can establish its original binding without guessing.
            if not host.store.exists(f"{tbl_key}/metadata/v1.metadata.json"):
                raise FdlError(f"missing original REST binding for {qual}")
        elif sharing and shared.eligible(res, files):
            prior = previous.catalog.get(name) if previous else None
            if (
                prior and prior["location"].startswith(host.url + "catalog/shared/")
                and previous.tables[name] == files
                and shared.matches(prior, t_uuid, res, language, files)
            ):
                if uploads:
                    verify_rest[shared.response_key(commit_id, name)] = uploads
                return qual, prior["location"] + "/metadata/v1.metadata.json", prior
            tbl_key = f"catalog/shared/{commit_id}/{qual}"
        keys = table_mod.table_keys(tbl_key, files)
        # Rebuilding deletion vectors or resolving geometry can require data
        # reads. Probe first for those tables even on a resumed push.
        create_table_first = create_first and not any(f.deletes for f in files) and not any(
            field.get("fdl:type") == "geometry" for field in res["schema"]["fields"]
        )
        if not create_table_first and not _needs_write(host.store, keys, existing is None):
            meta = table_mod.verify_table(host, tbl_key, t_uuid, stamp)
        elif bound and tbl_key.startswith("catalog/shared/"):
            raise FdlError(f"incomplete shared table {tbl_key}, restore its original metadata")
        else:
            meta = table_mod.write_table(
                host, stamp, res, language, tbl_key, t_uuid, None, files,
                uploads=uploads if create_table_first else None,
            )
            if uploads and create_table_first:
                namespace, ident = qual.split(".", 1)
                key = f"rest/{commit_id}/v1/namespaces/{namespace}/tables/{ident}"
                verify_rest[key] = uploads
        loc = f"{host.url}{tbl_key}/metadata/v1.metadata.json"
        return qual, loc, meta

    with ThreadPoolExecutor(max_workers=8) as pool:
        written = list(pool.map(_write_one, resources))

    if write_catalog:
        catalog = rest.Catalog()
        for qual, loc, meta in written:
            catalog.add(qual, loc, meta)
            if uploads and checks is not None and loc.startswith(host.url + "catalog/shared/"):
                verify_rest[shared.response_key(commit_id, qual, alias=True)] = uploads
        catalog.write(
            host.store, commit_id, verify=verify_rest,
            listings=uploads if checks is not None else None,
        )
        if uploads and checks is not None:
            # Only existence checks use these receipts. The pinned tables
            # and shared aliases still go through their semantic checks.
            checks.read_keys.update(k for k in uploads.confirmed if k.startswith("rest/"))

    desc_for_check = (
        manifest.parse_manifest(existing.bytes)
        if existing is not None
        else snap.descriptor
    )
    uploaded = local.remote(
        host, desc_for_check, read_keys=checks.read_keys if checks is not None else None,
        confirmed=uploads.confirmed if uploads else None, reuse=previous,
    )
    tables_match = uploaded.tables == snap.tables or (
        existing is not None
        and _tables_to_json(uploaded.tables) == _tables_to_json(snap.tables)
    )
    if not tables_match:
        raise FdlError(f"Iceberg tables on {host.name} differ from local commit {commit_id}")

    if checks is not None:
        checks.uploaded = uploaded
        if uploads:
            for name, doc in uploaded.catalog.items():
                key = shared.response_key(commit_id, name, alias=True)
                body = uploads.confirmed.get(key)
                if body is not None:
                    _verify_alias(key, body, doc)
                    checks.confirmed_aliases.add(key)
    if existing is not None:
        host.forget_read(project)
        fetch.pushed(project, host, commit_id, snap.descriptor)
        return

    if not host.store.create(target, bytes_to_write):
        winner = host.store.read(target)
        if winner is None:
            raise FdlError("manifest missing after concurrent push")
        _verify(winner.bytes)
    host.forget_read(project)
    fetch.pushed(project, host, commit_id, snap.descriptor)


def _tables_to_json(tables: manifest.Tables) -> dict[str, list[dict[str, Any]]]:
    return {name: [f.to_dict() for f in files] for name, files in tables.items()}


def _place_all(
    host: Host,
    files: list[tuple[StoredFile, Path]],
    documents: list[tuple[StoredFile, Path]],
    checked: dict[str, str],
    verified_sizes: dict[str, int] | None,
) -> None:
    seen: set[str] = set()
    unique: list[tuple[StoredFile, Path]] = []
    for sf, lp in files:
        if sf.path not in seen:
            seen.add(sf.path)
            unique.append((sf, lp))

    def _one(item: tuple[StoredFile, Path]) -> None:
        sf, lp = item
        place(
            host, sf.path, sf.require_bytes(), sf.hash, sf.mediatype, lp, checked,
            verified_sizes=verified_sizes,
        )

    # Do not race two writers for the same object.
    deferred = []
    for sf, lp in documents:
        if sf.path in seen:
            deferred.append((sf, lp))
        else:
            seen.add(sf.path)
            unique.append((sf, lp))
    if unique:
        # Keep the previous concurrency bound for memory-heavy uploads.
        large = sum(sf.require_bytes() > 1024 * 1024 for sf, _ in unique)
        workers = 16 if host.store.is_s3 and large <= 8 else 8
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(_one, unique))
    for item in deferred:
        _one(item)


def _needs_write(store: Store, keys: list[tuple[str, int | None]], new_commit: bool) -> bool:
    """Probe the last object first for new commits, including interrupted pushes."""
    if new_commit and keys:
        # Both writers finish with a metadata or config file. Its presence
        # never proves completeness, but its absence already requires a write.
        if not store.exists(keys[-1][0]):
            return True
        keys = keys[:-1]
    return bool(absent(store, keys))


def _verify_alias(key: str, body: bytes, doc: dict[str, Any]) -> None:
    try:
        response = json.loads(body)
    except ValueError as exc:
        raise FdlError(f"invalid shared REST alias at {key}") from exc
    if (
        not isinstance(response, dict) or response.get("metadata") != doc
        or response.get("metadata-location") != doc["location"] + "/metadata/v1.metadata.json"
    ):
        raise FdlError(f"inconsistent shared REST alias at {key}")


def missing(
    host: Host,
    commit_id: str,
    snap: manifest.Snapshot,
    *,
    read_keys: set[str] | None = None,
    confirmed_aliases: set[str] | None = None,
    verified_sizes: dict[str, int] | None = None,
) -> list[str]:
    """Return host keys required by `commit_id` that are missing or incomplete."""
    needed: list[tuple[str, int | None]] = [sf.key() for sf in manifest.all_files(snap)]
    tables_list = manifest.tables(snap.descriptor)
    verified: set[str] = set()
    aliases: dict[str, dict[str, Any]] = {}
    for res in tables_list:
        name = res.get("name")
        if not isinstance(name, str):
            raise FdlError("resource without name")
        tbl_key = f"{catalog_dir(commit_id)}{manifest.qualified(name)}"
        if name in snap.catalog:
            tbl_key, _ = local.table_location(host.url, commit_id, name, snap.catalog[name]["location"])
            if tbl_key.startswith("catalog/shared/"):
                # local.remote read all three objects and the pinned leaf under
                # this publish lock. Verify the second REST copy independently.
                verified.add(shared.response_key(commit_id, name))
                aliases[shared.response_key(commit_id, name, alias=True)] = snap.catalog[name]
                continue
        needed.extend(table_mod.table_keys(tbl_key, manifest.scan(snap.tables, name)))
    needed.extend(
        (k, None) for k in rest.keys(host.store, commit_id, tables_list)
        if k not in verified and k not in aliases
    )
    # Only reuse checks made under the current lock, for the same size.
    pending = []
    for key, size in dict.fromkeys(needed):
        if size is None:
            if read_keys and key in read_keys:
                continue
        elif verified_sizes and verified_sizes.get(key) == size:
            continue
        pending.append((key, size))
    store = host.store

    def _remaining() -> list[str]:
        if isinstance(store, S3Store) and os.environ.get("FDL_LIST_CATALOG") == "1":
            return _missing_s3(store, commit_id, pending)
        return absent(store, pending)

    if confirmed_aliases:
        for key in confirmed_aliases:
            aliases.pop(key, None)
    if not aliases:
        return _remaining()

    def _check(key: str) -> str | None:
        obj = host.store.read(key)
        if obj is None:
            return key
        _verify_alias(key, obj.bytes, aliases[key])
        return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        checks = pool.map(_check, aliases)
        return _remaining() + [key for key in checks if key is not None]


def _missing_s3(
    store: S3Store, commit_id: str, pending: list[tuple[str, int | None]]
) -> list[str]:
    """Only replace existence probes under the three immutable commit prefixes."""
    manifest.commit_ms(commit_id)
    prefixes = (catalog_dir(commit_id), f"rest/{commit_id}/v1/", f"rest/v1/{commit_id}/")
    groups = {
        prefix: {k for k, size in pending if size is None and k.startswith(prefix)}
        for prefix in prefixes
    }
    # Use HEAD for a lone key. List alongside the remaining size probes.
    batches = [(prefix, keys) for prefix, keys in groups.items() if len(keys) > 1]
    if not batches:
        return absent(store, pending)
    grouped = {key for _, keys in batches for key in keys}
    for key in grouped:
        check_key(key)
    with ThreadPoolExecutor(max_workers=len(batches)) as pool:
        jobs = [(pool.submit(store.listed_subset, prefix, keys), keys) for prefix, keys in batches]
        individual = [(k, n) for k, n in pending if n is not None or k not in grouped]
        missing = set(absent(store, individual))
        fallback = set()
        for job, keys in jobs:
            if job.result() != keys:
                fallback.update(keys)
    if fallback:
        missing.update(absent(store, [(key, None) for key in fallback]))
    return [key for key, _ in pending if key in missing]
