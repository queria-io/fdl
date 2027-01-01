"""Immutable release records. Only these records can populate the public index."""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import Future, ThreadPoolExecutor
import json
import os
from typing import Any

from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.host import Host
from fdl.manifest import CATALOG_SCHEMA, EXPIRED
from fdl.project import SOURCE, STATE_DIR
from fdl.semver import Version
from fdl.store import Object, S3Store, Store, _atomic_write_file
from fdl.versions import (
    Listed, check_expired, expiration, next_versions, parse_list,
    retry_conflicts, write_list,
)

DIR = "releases/"


def _key(number: Version, expired: bool = False) -> str:
    return f"{DIR}{number}{'.expired' if expired else ''}.json"


class _RecordCache:
    """Evidence for verified GETs, never a replacement for a fresh LIST."""

    def __init__(self, store: S3Store) -> None:
        assert store.project_root is not None
        self.path = store.project_root / STATE_DIR / "release-checks-v1.json"
        self.scope = (store.client.meta.endpoint_url, store.region, store.bucket, store.prefix)
        self.listed: dict[str, tuple[str, int]] = {}
        self.checked: set[str] = set()
        self.observed: dict[str, tuple[str, int]] = {}
        try:
            data = json.loads(self.path.read_bytes())
            if isinstance(data, list) and all(isinstance(t, str) for t in data):
                self.checked = set(data)
        except (OSError, ValueError, RecursionError):
            pass

    def token(self, version: Listed, entry: dict[str, Any], previous: Version | None) -> str | None:
        record = self.listed.get(_key(version.number))
        marker = self.listed.get(_key(version.number, True))
        if record is None or (marker is None) != version.is_active():
            return None
        fields = (self.scope, version.package_id, version.package_name, str(previous), entry, record, marker)
        return sha256_bytes(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode())

    def save(self, tokens: set[str]) -> None:
        if tokens == self.checked:
            return
        try:
            body = json.dumps(sorted(tokens)).encode()
            _atomic_write_file(self.path, True, lambda file: file.write(body))
        except OSError:
            pass


def _read(store: Store, key: str, cache: _RecordCache | None = None) -> dict[str, Any]:
    obj = store.read(key)
    if obj is None:
        raise FdlError(f"missing {key}")
    try:
        data = json.loads(obj.bytes)
    except (UnicodeError, ValueError) as exc:
        raise FdlError(f"invalid {key}") from exc
    if not isinstance(data, dict):
        raise FdlError(f"invalid {key}")
    if cache and obj.etag:
        cache.observed[key] = (obj.etag, len(obj.bytes))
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


def _project(
    store: Store, number: Version, previous: Version | None, *,
    listing: Future[set[str] | None] | None = None, cache: _RecordCache | None = None,
) -> dict[str, Any]:
    """Derive one public entry. Never trust a lifecycle state supplied by the index."""
    key = _key(number)
    entry = _read(store, key, cache)
    expected = str(previous) if previous is not None else None
    if entry.pop("previous", None) != expected:
        raise FdlError(f"missing or inconsistent predecessor of {key}: run `fdl host repair` first")
    if entry.get("name") != str(number) or EXPIRED in entry:
        raise FdlError(f"invalid release record {key}")
    marker = _key(number, True)
    present = listing.result() if listing else None
    expired = marker in present if present is not None else store.exists(marker)
    if expired:
        try:
            entry[EXPIRED] = expiration(_read(store, marker, cache).get(EXPIRED))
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


def check_records(
    store: Store, versions: Sequence[Listed], index: dict[str, Any], *,
    listing: Future[set[str] | None] | None = None, cache: _RecordCache | None = None,
    probed: bool = False,
) -> set[str]:
    """Verify the chain and lifecycle. Expiration always uses direct reads."""
    ordered = sorted(versions, key=lambda v: v.number)
    # Start cold GETs without waiting for LIST. A warm cache must see all pages first.
    present = listing.result() if listing and (probed or (cache and cache.checked)) else None

    tokens: set[str] = set()
    pending: list[int] = []
    # Keep cache hits out of the I/O pool, including for long histories.
    for i, version in enumerate(ordered):
        if present is not None and (_key(version.number, True) in present) == (version.expired is not None):
            if probed:
                continue
            if cache:
                previous = ordered[i - 1].number if i else None
                token = cache.token(version, index["resources"][version.position], previous)
                if token and token in cache.checked:
                    tokens.add(token)
                    continue
        pending.append(i)

    def check(i: int) -> str | None:
        version = ordered[i]
        previous = ordered[i - 1].number if i else None
        expected = index["resources"][version.position]
        key, marker = _key(version.number), _key(version.number, True)
        entry = _project(store, version.number, previous, listing=listing, cache=cache)
        if entry != expected:
            raise FdlError(f"version {version.number} conflicts with {key}: run `fdl host repair` first")
        if cache and cache.observed.get(key) == cache.listed.get(key):
            if version.is_active() or cache.observed.get(marker) == cache.listed.get(marker):
                return cache.token(version, expected, previous)
        return None

    with ThreadPoolExecutor(max_workers=16) as pool:
        tokens.update(token for token in pool.map(check, pending) if token)
        # Completion of an expiration is mutable, even for verified records.
        list(pool.map(lambda v: _pending(store, v), (v for v in ordered if v.expired is not None)))
    return tokens


def current(
    store: Store, *, probed: Object | None = None, retrying: bool = False,
) -> Object | None:
    """Check that the index neither omitted nor reassigned a recorded release."""
    def _attempt() -> tuple[Object | None] | None:
        nonlocal retrying
        first, retrying = not retrying, True
        cur = store.read(SOURCE)
        index = parse_list(cur.bytes) if cur else {}
        versions = Listed.read(index) if cur else []
        same = first and probed is not None and cur is not None and probed.bytes == cur.bytes
        candidates = {_key(n) for n in next_versions(versions)}
        try:
            if versions and isinstance(store, S3Store) and os.environ.get("FDL_LIST_RELEASES") == "1":
                cache = None
                if first and not same and store.project_root is not None and os.environ.get("FDL_CACHE_RELEASES") == "1":
                    cache = _RecordCache(store)

                def list_keys() -> set[str] | None:
                    required = {_key(v.number) for v in versions}
                    wanted = required | candidates | {_key(v.number, True) for v in versions}
                    if cache:
                        present = store.listed_subset(DIR, wanted, validators=cache.listed)
                    else:
                        present = store.listed_subset(DIR, wanted)
                    if present is None or not required.issubset(present):
                        if cache:
                            cache.listed.clear()
                        return None
                    return present

                with ThreadPoolExecutor(max_workers=1) as pool:
                    listing = pool.submit(list_keys)
                    tokens = check_records(store, versions, index, listing=listing, cache=cache, probed=same)
                    present = listing.result()
                found = bool(present & candidates) if present is not None else any(map(store.exists, candidates))
                if found:
                    raise FdlError("unindexed release: run `fdl host repair` first")
                check_expired(versions, None)
                if cache:
                    cache.save(tokens)
            elif not same:
                with ThreadPoolExecutor(max_workers=3) as pool:
                    probes = [pool.submit(store.exists, key) for key in candidates]
                    check_records(store, versions, index)
                    if any(probe.result() for probe in probes):
                        raise FdlError("unindexed release: run `fdl host repair` first")
                check_expired(versions, None)
        except FdlError:
            # Another publisher may have advanced the index during an unlocked preflight.
            reread = store.read(SOURCE)
            if (cur.bytes if cur else None) != (reread.bytes if reread else None):
                return None
            raise
        return (cur,)

    return retry_conflicts(_attempt)[0]


def recorded(store: Store) -> list[Version]:
    numbers: set[Version] = set()
    expired: set[Version] = set()
    for filename in store.list(DIR):
        if not filename.endswith(".json"):
            continue
        stem = filename.removesuffix(".json")
        number = stem.removesuffix(".expired")
        try:
            version = Version.parse(number)
        except ValueError as exc:
            raise FdlError(f"invalid release key {filename}") from exc
        if str(version) != number:
            raise FdlError(f"invalid release key {filename}")
        (numbers if stem == number else expired).add(version)
    if expired - numbers:
        raise FdlError(f"missing {_key(min(expired - numbers))}")
    return sorted(numbers)


def repair(host: Host) -> tuple[list[Listed], bool]:
    """Rebuild the index only from the identity reservation and verified records."""
    store = host.store

    def _attempt() -> tuple[list[Listed], bool] | None:
        cur = store.read(SOURCE)
        identity = _read(store, "commits/ID")
        numbers = recorded(store)
        if not numbers:
            raise FdlError(f"host {host.name} has no records in {DIR} to make the version list from")

        def project(i: int) -> dict[str, Any]:
            return _project(store, numbers[i], numbers[i - 1] if i else None)

        with ThreadPoolExecutor(max_workers=16) as pool:
            rebuilt = {
                "$schema": CATALOG_SCHEMA,
                "profile": "data-package-catalog",
                "name": identity.get("name"),
                "id": identity.get("id"),
                "resources": list(pool.map(project, range(len(numbers)))),
            }
            versions = Listed.read(rebuilt)

            def verify(version: Listed) -> None:
                if version.expired is not None:
                    _pending(store, version)
                else:
                    manifest = store.read(version.path)
                    if manifest is None:
                        raise FdlError(f"missing {version.path}")
                    version.verified(manifest.bytes)

            list(pool.map(verify, versions))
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
                for entry in entries:
                    if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"] not in known:
                        raise FdlError(f"unrecorded version {entry.get('name')!r}: check release history")
            if "title" in old:
                rebuilt["title"] = old["title"]
        if old == rebuilt:
            return versions, False
        return (versions, True) if write_list(store, cur, rebuilt) else None

    return store.exclusive(lambda: retry_conflicts(_attempt))
