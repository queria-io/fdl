"""`releases/`: immutable per-version records backing the host's version list.

The version list is what everyone reads, and the only thing that decides
which versions exist. The records are written after it, so that `fdl host repair`
can rebuild the list if it is lost or damaged.
"""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
import copy
import json
import os
from typing import Any

from fdl.errors import FdlError
from fdl.host import Host
from fdl.manifest import CATALOG_SCHEMA, EXPIRED, EXPIRING, WITHDRAWN, dataset_id
from fdl.project import SOURCE, STATE_DIR
from fdl.semver import Version
from fdl.store import Object, S3Store, Store, _atomic_write_file
from fdl.disk import sha256_bytes
from fdl.versions import (
    Listed,
    next_versions,
    parse_list,
    read_list,
    reservation,
    retry_conflicts,
    stored_manifest,
    write_list,
)

DIR = "releases/"
PROBE_WORKERS = 16
# What happened to a version later goes to a file of its own.
MARKS: tuple[tuple[str, str], ...] = (
    (WITHDRAWN, ".withdrawn"),
    (EXPIRED, ".expired"),
)


class Recorded:
    """The records of a host: each version and any later lifecycle mark."""

    def __init__(self, records: list[tuple[Version, str | None]]) -> None:
        self.records = records

    @classmethod
    def read(cls, store: Store) -> Recorded:
        """Read records before the version list.

        A record follows its list, so the list then has at least as much,
        even while other writers publish concurrently.
        """
        names = store.list(DIR)
        records: list[tuple[Version, str | None]] = []
        for name in names:
            if not name.endswith(".json"):
                continue
            stem = name[: -len(".json")]
            matched_mark: str | None = None
            number_str = stem
            for mark, suffix in MARKS:
                if stem.endswith(suffix):
                    matched_mark = mark
                    number_str = stem[: -len(suffix)]
                    break
            try:
                version = Version.parse(number_str)
            except ValueError:
                continue
            records.append((version, matched_mark))
        return cls(records)

    def check(self, versions: Sequence[Listed]) -> None:
        """Refuse to proceed from a version list that lost recorded history."""
        for number, mark in self.records:
            listed = next((v for v in versions if v.number == number), None)
            if listed is None:
                complete = False
            elif mark == WITHDRAWN:
                complete = listed.withdrawn is not None
            elif mark is not None:
                complete = listed.expired is not None
            else:
                complete = True
            if not complete:
                raise FdlError(
                    f"the version list lost what `releases/` records about version {number}: "
                    "run `fdl host repair` first"
                )


def _key(number: Version, mark: str | None) -> str:
    suffix = next((s for m, s in MARKS if m == mark), "")
    return f"{DIR}{number}{suffix}.json"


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

    def token(self, v: Listed) -> str | None:
        validator = self.listed.get(_key(v.number, None))
        if validator is None:
            return None
        fields = (self.scope, v.package_id, v.package_name, str(v.number), v.commit,
                  v.path, v.hash, v.withdrawn, v.expired, v.expiring, validator)
        return sha256_bytes(json.dumps(fields, separators=(",", ":")).encode())

    def pending(self, versions: Sequence[Listed]) -> list[Listed]:
        return [v for v in versions if self.token(v) not in self.checked]

    def save(self, versions: Sequence[Listed]) -> None:
        tokens = set()
        for version in versions:
            key = _key(version.number, None)
            token = self.token(version)
            if token and (token in self.checked or self.observed.get(key) == self.listed[key]):
                tokens.add(token)
        if tokens == self.checked:
            return
        try:
            body = json.dumps(sorted(tokens)).encode()
            _atomic_write_file(self.path, True, lambda file: file.write(body))
        except OSError:
            pass


def check_records(
    store: Store, versions: Sequence[Listed], *, cache: _RecordCache | None = None,
) -> None:
    """A mutable index cannot reassign an already recorded version, even after expiration."""
    def check(version: Listed) -> None:
        key = _key(version.number, None)
        obj = store.read(key)
        if obj is None:
            # The release may have reached the index just before an interrupted append.
            return
        try:
            record, = Listed.read({"resources": [json.loads(obj.bytes)]})
        except (ValueError, FdlError) as exc:
            raise FdlError(f"invalid release record {key}: {exc}") from exc
        if (
            record.number != version.number or record.commit != version.commit
            or record.path != version.path
            or (version.is_active() and record.hash != version.hash)
        ):
            raise FdlError(f"version {version.number} conflicts with {key}: run `fdl host repair` first")

        if cache and obj.etag:
            cache.observed[key] = (obj.etag, len(obj.bytes))

    if versions:
        with ThreadPoolExecutor(max_workers=16) as pool:
            list(pool.map(check, versions))


def current(
    store: Store, *, probed: Object | None = None, retrying: bool = False,
) -> Object | None:
    """Read the version list unless it lost its newest versions or marks.

    Publish-only credentials need not allow LIST. By default probe individual
    keys, and do the same if the optional listing cannot be trusted.
    """

    def _attempt() -> tuple[Object | None] | None:
        cur = store.read(SOURCE)
        # Only the original lock holder can reuse immutable record checks.
        # Keep fresh opt-in marker listings. A retry must redo both checks.
        nonlocal probed, retrying
        first, retrying = not retrying, True
        previous, probed = probed, None
        if previous is not None and cur is not None and cur.bytes == previous.bytes:
            if os.environ.get("FDL_LIST_RELEASES") == "1":
                if not _markers(cur, Listed.read(parse_list(cur.bytes))):
                    return None
            return (cur,)
        versions = Listed.read(parse_list(cur.bytes)) if cur is not None else []
        cache = None
        if (
            first and versions and isinstance(store, S3Store) and store.project_root is not None
            and os.environ.get("FDL_LIST_RELEASES") == "1"
            and os.environ.get("FDL_CACHE_RELEASES") == "1"
        ):
            cache = _RecordCache(store)
        if cache and cache.checked:
            if not _markers(cur, versions, cache):
                return None
            check_records(store, cache.pending(versions), cache=cache)
        elif versions and isinstance(store, S3Store):
            # A cold cache has no hits. Overlap all GETs with the LIST.
            with ThreadPoolExecutor(max_workers=1) as pool:
                records = pool.submit(check_records, store, versions, cache=cache)
                if not _markers(cur, versions, cache):
                    return None
                records.result()
        else:
            if not _markers(cur, versions):
                return None
            check_records(store, versions)
        if cache:
            cache.save(versions)
        return (cur,)

    def _markers(
        cur: Object | None, versions: Sequence[Listed], cache: _RecordCache | None = None,
    ) -> bool:
        kept = [v for v in versions if v.withdrawn is None and v.expired is None]
        checks: list[tuple[Version, str | None]] = [(num, None) for num in next_versions(versions)]
        for v in kept:
            for mark, _ in MARKS:
                checks.append((v.number, mark))

        keys = [_key(number, mark) for number, mark in checks]
        present = None
        if (
            kept
            and isinstance(store, S3Store)
            and os.environ.get("FDL_LIST_RELEASES") == "1"
        ):
            # A missing ordinary record can indicate an incomplete listing
            # or an interrupted publication. Use individual checks in either case.
            expected = {_key(v.number, None) for v in kept}
            if cache:
                wanted = expected.union(keys, (_key(v.number, None) for v in versions))
                present = store.listed_subset(DIR, wanted, validators=cache.listed)
            else:
                present = store.listed_subset(DIR, expected.union(keys))
            if present is not None and not expected.issubset(present):
                present = None
        if present is None:
            if cache:
                cache.listed.clear()
            with ThreadPoolExecutor(max_workers=PROBE_WORKERS) as pool:
                present = {key for key, exists in zip(keys, pool.map(store.exists, keys)) if exists}

        for (number, _), key in zip(checks, keys):
            if key not in present:
                continue
            # Another run may have updated the list in the meantime.
            reread = store.read(SOURCE)
            old_bytes = cur.bytes if cur is not None else None
            new_bytes = reread.bytes if reread is not None else None
            if new_bytes != old_bytes:
                return False
            raise FdlError(
                f"the version list lost what `releases/` records about version {number}: "
                "run `fdl host repair` first"
            )
        return True

    return retry_conflicts(_attempt)[0]


def append(host: Host, *, new_list: dict[str, Any] | None = None) -> None:
    """Record the newest versions of the list back to one that already has a record."""
    store = host.store
    # Only the winner of the conditional write can supply the list just
    # installed under this lock. current() already probed its new record.
    if new_list is None:
        _, data = read_list(host)
    else:
        data = new_list
    try:
        entries: list[Any] = []
        for version in reversed(Listed.read(data)):
            if (new_list is None or entries) and store.exists(_key(version.number, None)):
                break
            entries.append(data["resources"][version.position])
        # Write oldest first so an interrupted run leaves no gap.
        entries.reverse()
        _write(store, {"resources": entries}, Recorded([]))
    except FdlError as exc:
        raise FdlError(f"version published but not recorded; run the command again: {exc}") from exc


def record(host: Host) -> None:
    """Record everything in the version list that does not have a record yet."""
    _, data = read_list(host)
    recorded = Recorded.read(host.store)
    try:
        _write(host.store, data, recorded)
    except FdlError as exc:
        raise FdlError(
            f"version list updated but not recorded; run the command again: {exc}"
        ) from exc


def _write(store: Store, data: dict[str, Any], recorded: Recorded) -> None:
    """Write missing release records for entries in `data`."""
    resources = data.get("resources")
    if not isinstance(resources, list):
        return
    existing = set(recorded.records)
    for entry in resources:
        try:
            versions = Listed.read({"resources": [entry]})
        except FdlError:
            continue
        entry_copy = copy.deepcopy(entry)
        records: list[tuple[str | None, Any]] = []
        if isinstance(entry_copy, dict):
            entry_copy.pop(EXPIRING, None)
            for mark, _ in MARKS:
                if mark in entry_copy:
                    value = entry_copy.pop(mark)
                    records.append((mark, {mark: value}))
        # A mark means nothing without the publication record.
        records.insert(0, (None, entry_copy))
        for version in versions:
            for mark, rec in records:
                if (version.number, mark) not in existing:
                    raw = json.dumps(rec, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                    store.create(_key(version.number, mark), raw)


def repair(host: Host) -> tuple[list[Listed], bool]:
    """Rebuild the version list from `releases/`. Returns `(versions, changed)`."""

    def _work() -> tuple[list[Listed], bool]:
        store = host.store

        def _attempt() -> tuple[dict[str, Any], bool] | None:
            cur = store.read(SOURCE)
            old: dict[str, Any] | None = None
            if cur is not None:
                try:
                    parsed = json.loads(cur.bytes.decode("utf-8"))
                    if isinstance(parsed, dict):
                        old = parsed
                except (UnicodeDecodeError, json.JSONDecodeError):
                    old = None
            if old is not None:
                _write(store, old, Recorded.read(store))
            rebuilt = _rebuild(host, old)
            if old == rebuilt:
                return (rebuilt, False)
            written = write_list(store, cur, rebuilt)
            return (rebuilt, True) if written else None

        rebuilt, changed = retry_conflicts(_attempt)
        # An earlier run may have stopped before updating the REST catalog.
        sync_latest(host)
        return Listed.read(rebuilt), changed

    return host.store.exclusive(_work)


def _rebuild(host: Host, old: dict[str, Any] | None) -> dict[str, Any]:
    store = host.store
    records = Recorded.read(store).records

    def _load(item: tuple[Version, str | None]) -> tuple[Version, str | None, Any]:
        number, mark = item
        k = _key(number, mark)
        obj = store.read(k)
        if obj is None:
            raise FdlError(f"missing {k}")
        try:
            parsed = json.loads(obj.bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FdlError(f"invalid {k}: {exc}") from exc
        return (number, mark, parsed)

    with ThreadPoolExecutor(max_workers=16) as pool:
        loaded = list(pool.map(_load, records))

    marks: list[tuple[Version, str | None, Any]] = []
    entries: dict[Version, Any] = {}
    for number, mark, rec in loaded:
        if mark is not None:
            marks.append((number, mark, rec))
        else:
            if not isinstance(rec, dict) or rec.get("fdl:version") != str(number):
                raise FdlError(f"version mismatch in {_key(number, None)}")
            entries[number] = rec

    if not entries:
        raise FdlError(f"host {host.name} has no records in {DIR} to make the version list from")

    for number, mark, rec in marks:
        assert mark is not None
        entry = entries.get(number)
        if not isinstance(entry, dict):
            raise FdlError(f"missing {_key(number, None)}")
        entry[mark] = rec.get(mark) if isinstance(rec, dict) else None
        # Neither is true once the files and manifest are gone.
        entry.pop("fdl:catalog", None)
        entry.pop("hash", None)

    sorted_entries = [entries[v] for v in sorted(entries)]
    old_resources = old.get("resources") if isinstance(old, dict) else None
    for entry in sorted_entries:
        if not isinstance(entry, dict):
            continue
        listed = isinstance(old_resources, list) and any(e == entry for e in old_resources)
        # Nothing records that the files are gone: `fdl host expire --resume` has to
        # delete them again before anybody relies on them.
        if EXPIRED in entry and WITHDRAWN not in entry and not listed:
            entry[EXPIRING] = True

    if old is not None:
        result = copy.deepcopy(old)
    else:
        active = next(
            (
                e
                for e in reversed(sorted_entries)
                if isinstance(e, dict) and EXPIRED not in e and WITHDRAWN not in e
            ),
            sorted_entries[-1],
        )
        commit_id = active.get("fdl:commit") if isinstance(active, dict) else None
        if not isinstance(commit_id, str):
            raise FdlError("invalid record")
        manifest = stored_manifest(store, commit_id)
        result = {
            "$schema": CATALOG_SCHEMA,
            "profile": "data-package-catalog",
            "name": manifest.get("name", "dataset"),
        }
        ds_id = dataset_id(manifest)
        if ds_id is not None:
            result["id"] = ds_id

    result["resources"] = sorted_entries
    if "id" in result:
        reservation(store, result["id"], result.get("name", ""))
    Listed.read(result)
    return result


def sync_latest(host: Host, *, verified: str | None = None) -> None:
    """Point readers of the REST catalog to the latest version in the list."""
    from fdl import rest

    try:
        def _attempt() -> bool | None:
            nonlocal verified
            checked, verified = verified, None
            return True if rest.sync_latest(host.store, verified=checked) else None

        retry_conflicts(_attempt)
    except FdlError as exc:
        raise FdlError(
            f"version list updated but catalog update failed; run the command again: {exc}"
        ) from exc
