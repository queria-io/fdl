"""Immutable release records. Only these records can populate the public index."""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
import json
from typing import Any

from fdl.errors import FdlError
from fdl.host import Host
from fdl.manifest import CATALOG_SCHEMA, EXPIRED
from fdl.project import SOURCE
from fdl.semver import Version
from fdl.store import Object, Store
from fdl.versions import (
    Listed, check_expired, expiration, next_versions, parse_list,
    retry_conflicts, write_list,
)

DIR = "releases/"


def _key(number: Version, expired: bool = False) -> str:
    return f"{DIR}{number}{'.expired' if expired else ''}.json"


def _read(store: Store, key: str) -> dict[str, Any]:
    obj = store.read(key)
    if obj is None:
        raise FdlError(f"missing {key}")
    try:
        data = json.loads(obj.bytes)
    except (UnicodeError, ValueError) as exc:
        raise FdlError(f"invalid {key}") from exc
    if not isinstance(data, dict):
        raise FdlError(f"invalid {key}")
    return data


def _create(store: Store, key: str, data: dict[str, Any]) -> None:
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
    if not store.create(key, raw) and _read(store, key) != data:
        raise FdlError(f"conflicting reservation {key}: run `fdl host repair` first")


def reserve(store: Store, number: Version, entry: dict[str, Any], versions: Sequence[Listed]) -> None:
    """Bind a number before updating the index. Only the record carries the predecessor."""
    record = entry.copy()
    if versions:
        record["previous"] = str(max(v.number for v in versions))
    _create(store, _key(number), record)


def retire(store: Store, number: Version, when: str) -> None:
    _create(store, _key(number, True), {EXPIRED: when})


def _project(store: Store, number: Version, previous: Version | None) -> dict[str, Any]:
    """Derive one public entry. Never trust a lifecycle state supplied by the index."""
    key = _key(number)
    entry = _read(store, key)
    expected = str(previous) if previous is not None else None
    if entry.pop("previous", None) != expected:
        raise FdlError(f"missing or inconsistent predecessor of {key}: run `fdl host repair` first")
    if entry.get("name") != str(number) or EXPIRED in entry or "fdl:version" in entry:
        raise FdlError(f"invalid release record {key}")
    marker = _key(number, True)
    if store.exists(marker):
        try:
            entry[EXPIRED] = expiration(_read(store, marker).get(EXPIRED))
        except FdlError as exc:
            raise FdlError(f"invalid {marker}: {exc}") from exc
        entry.pop("hash", None)
    return entry


def _pending(store: Store, version: Listed) -> None:
    if version.expired is not None:
        # Expiration deletes the descriptor last, after the shared-file barrier.
        version.expiring = store.exists(version.path)
        if not version.expiring and not store.exists(f"expiration/{version.commit}.json"):
            raise FdlError(f"missing expiration checkpoint for version {version.number}")


def check_records(store: Store, versions: Sequence[Listed], index: dict[str, Any]) -> None:
    """Verify all predecessors concurrently, requiring GET/HEAD but never LIST."""
    from fdl import migration

    if any(v.legacy for v in versions):
        migration.check_prefix(store, index, list(versions))
    elif store.exists(migration.KEY):
        raise FdlError("missing migrated history: run `fdl host repair` first")
    ordered = sorted(versions, key=lambda v: v.number)

    def check(i: int) -> None:
        version = ordered[i]
        if version.legacy:
            migration.check_record(store, version, index["resources"][version.position])
            return
        entry = _project(store, version.number, ordered[i - 1].number if i else None)
        if entry != index["resources"][version.position]:
            raise FdlError(f"version {version.number} conflicts with {_key(version.number)}: run `fdl host repair` first")
        _pending(store, version)

    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(check, range(len(ordered))))


def current(store: Store) -> Object | None:
    """Check that the index neither omitted nor reassigned a recorded release."""
    cur, pending = publication_state(store)
    if pending is not None:
        raise FdlError("unindexed gateway release: retry with fdl publish COMMIT_ID")
    return cur


def publication_state(store: Store) -> tuple[Object | None, dict[str, Any] | None]:
    """Return a verified index and, on a gateway, at most one interrupted reservation."""
    def _attempt() -> tuple[Object | None, dict[str, Any] | None] | None:
        record = None
        cur = store.read(SOURCE)
        index = parse_list(cur.bytes) if cur else {}
        versions = Listed.read(index) if cur else []
        try:
            with ThreadPoolExecutor(max_workers=3) as pool:
                probes = {n: pool.submit(store.exists, _key(n)) for n in next_versions(versions)}
                check_records(store, versions, index)
                found = [n for n, probe in probes.items() if probe.result()]
                if found:
                    if not store.is_gateway or len(found) != 1:
                        raise FdlError("unindexed release: run `fdl host repair` first")
                    # Gateways do not permit LIST. Only resume a single immediate
                    # successor, with a verified predecessor, under the writer lock.
                    prev = max((v.number for v in versions), default=None)
                    record = _project(store, found[0], prev)
            check_expired(versions, None)
        except FdlError:
            # Another publisher may have advanced the index during an unlocked preflight.
            reread = store.read(SOURCE)
            if (cur.bytes if cur else None) != (reread.bytes if reread else None):
                return None
            raise
        return cur, record

    return retry_conflicts(_attempt)


def recorded(store: Store) -> list[Version]:
    numbers: set[Version] = set()
    expired: set[Version] = set()
    for filename in store.list(DIR):
        if not filename.endswith(".json"):
            continue
        stem = filename.removesuffix(".json")
        number = stem.removesuffix(".expired") if stem.endswith(".expired") else stem.removesuffix(".withdrawn")
        try:
            version = Version.parse(number)
        except ValueError as exc:
            raise FdlError(f"invalid release key {filename}") from exc
        if str(version) != number:
            raise FdlError(f"invalid release key {filename}")
        if stem.endswith(".withdrawn") and "fdl:version" not in _read(store, _key(version)):
            raise FdlError(f"withdrawal marker for modern release {number}")
        (numbers if stem == number else expired).add(version)
    if expired - numbers:
        raise FdlError(f"missing {_key(min(expired - numbers))}")
    return sorted(numbers)


def verify_active(host: Host, version: Listed) -> None:
    """Check a modern release before recovering or acknowledging it."""
    from fdl import manifest, publish
    from fdl.host import absent

    # Deletion can stop after the checkpoint but before removing the
    # descriptor. Its presence alone is not evidence of a live release.
    if host.store.exists(f"expiration/{version.commit}.json"):
        raise FdlError(f"missing expiration record for {version.number}; restore it before repair")
    snap = version.manifest(host)
    publish.verify_listings(host, version.commit, snap.descriptor)
    missing = absent(host.store, [sf.key() for sf in manifest.all_files(snap)])
    if missing:
        raise FdlError(f"incomplete release {version.number}: missing or invalid {missing[0]}")


def repair(host: Host, *, _locked: bool = False, _dry_run: bool = False) -> tuple[list[Listed], bool]:
    """Rebuild the index only from the identity reservation and verified records."""
    from fdl import migration

    store = host.store

    def _attempt() -> tuple[list[Listed], bool] | None:
        cur = store.read(SOURCE)
        identity = _read(store, "commits/ID")
        numbers = recorded(store)
        if not numbers:
            raise FdlError(f"host {host.name} has no records in {DIR} to make the version list from")

        prefix: dict[str, Any] = {}
        offset = 0
        if store.exists(migration.KEY):
            saved = _read(store, migration.KEY)
            prefix = migration.original(saved)
            if not identity.get("id") or not identity.get("name") or saved.get("id") != identity["id"]:
                raise FdlError("migration identity mismatch")
            legacy = migration.verify(store, prefix, identity)
            offset = len(legacy)
            if numbers[:offset] != sorted(v.number for v in legacy) or len(numbers) <= offset:
                raise FdlError("incomplete migration: resume `fdl host migrate`")
        elif "fdl:version" in _read(store, _key(numbers[0])):
            raise FdlError("missing legacy checkpoint")

        def project(i: int) -> dict[str, Any]:
            return _project(store, numbers[i], numbers[i - 1] if i else None)

        with ThreadPoolExecutor(max_workers=16) as pool:
            rebuilt = {
                **prefix,
                "$schema": CATALOG_SCHEMA,
                "profile": "data-package-catalog",
                "name": identity.get("name"),
                "id": identity.get("id"),
                "resources": prefix.get("resources", []) + list(pool.map(project, range(offset, len(numbers)))),
            }
            versions = Listed.read(rebuilt)
            if offset:
                migration.check_prefix(store, rebuilt, versions)

        # Each catalog scan already parallelizes table and object requests.
        # A reservation may have outlived an interrupted publish. Do not make
        # the release visible until the stored catalog is readable again.
        for version in versions[offset:]:
            if version.expired is not None:
                _pending(store, version)
                continue
            verify_active(host, version)
        old = None
        if cur is not None:
            try:
                old = parse_list(cur.bytes)
            except FdlError:
                pass
        if old is not None:
            # A missing last record could otherwise let a published number be reassigned.
            entries = old.get("resources")
            if isinstance(entries, list):
                known = {str(n) for n in numbers}
                active = {str(v.number) for v in versions if v.is_active()}
                for entry in entries:
                    if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"] not in known:
                        raise FdlError(f"unrecorded version {entry.get('name')!r}: check release history")
                    if isinstance(entry, dict) and (EXPIRED in entry or "fdl:withdrawn" in entry):
                        number = entry.get("fdl:version", entry.get("name"))
                        if isinstance(number, str) and number in active:
                            raise FdlError(f"missing retirement record for {number}; restore it before repair")
            if offset and isinstance(entries, list):
                legacy_rows = [r for r in entries if isinstance(r, dict) and "fdl:version" in r]
                if any(row not in prefix["resources"] for row in legacy_rows):
                    raise FdlError("legacy history changed; restore the verified index before repair")
            if "title" in old:
                rebuilt["title"] = old["title"]
        if _dry_run or old == rebuilt:
            return versions, False
        return (versions, True) if write_list(store, cur, rebuilt) else None

    return retry_conflicts(_attempt) if _locked or _dry_run else store.exclusive(lambda: retry_conflicts(_attempt))
