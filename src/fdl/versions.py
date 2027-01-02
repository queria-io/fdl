"""The version list of a host."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
import json
import re
from typing import Any, TypeVar

from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.host import Host
from fdl.manifest import (
    CATALOG_SCHEMA,
    EXPIRED,
    Published,
    Snapshot,
    commit_ms,
    dataset_id,
    manifest_name,
    parse_manifest,
)
from fdl.project import SOURCE
from fdl.semver import Version
from fdl.store import Object, Store
from fdl.uuidv7 import parse_uuid

T = TypeVar("T")

MAX_RETRIES = 5
FIRST = Version(1, 0, 0)
FIRST_MINOR = Version(0, 1, 0)


def expiration(value: Any) -> str:
    if isinstance(value, str):
        try:
            parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
            if parsed.strftime("%Y-%m-%dT%H:%M:%SZ") == value:
                return value
        except ValueError:
            pass
    raise FdlError(f"invalid {EXPIRED} timestamp")


@dataclass
class Listed:
    """A version entry in a host's version list."""

    position: int
    number: Version
    commit: str
    # Expiration timestamp, or the withdrawal reason for a historical entry.
    expired: str | None
    # Derived from the writer records, never serialized in the index.
    expiring: bool
    path: str
    hash: str | None
    package_id: str | None = None
    package_name: str | None = None
    legacy: bool = False
    withdrawn: str | None = None

    @classmethod
    def read(cls, version_list: dict[str, Any]) -> list[Listed]:
        entries = version_list.get("resources") if isinstance(version_list, dict) else None
        if not isinstance(entries, list):
            raise FdlError("version list has no resources")
        identity = version_list.get("id")
        name = version_list.get("name")
        has_old = any(isinstance(row, dict) and "fdl:version" in row for row in entries)
        old_only = has_old and all(isinstance(row, dict) and "fdl:version" in row for row in entries)
        if not isinstance(name, str) or not name or (not old_only and "id" not in version_list):
            raise FdlError("version list requires a dataset id and name")
        if "id" in version_list:
            _check_id(identity)
        if has_old and not old_only and (
            version_list.get("$schema") != CATALOG_SCHEMA or version_list.get("profile") != "data-package-catalog"
        ):
            raise FdlError("mixed version list requires the FDL catalog schema and profile")
        previous: Version | None = None
        highest_old = -1
        result: list[Listed] = []
        seen_versions: set[Version] = set()
        seen_commits: set[str] = set()
        for position, entry in enumerate(entries):
            if not isinstance(entry, dict):
                raise FdlError(f"version {position} of the list must be an object")

            def _text(key: str, _entry: dict[str, Any] = entry, _pos: int = position) -> str:
                val = _entry.get(key)
                if not isinstance(val, str):
                    raise FdlError(f"version {_pos} of the list has no {key}")
                return val

            legacy = "fdl:version" in entry
            raw_version = _text("fdl:version" if legacy else "name")
            if legacy and "name" in entry and entry["name"] != raw_version:
                raise FdlError("name and fdl:version disagree")
            if "fdl:expiring" in entry:
                raise FdlError("unsupported version property fdl:expiring")
            withdrawn = entry.get("fdl:withdrawn")
            if "fdl:withdrawn" in entry and (
                not legacy or EXPIRED in entry or not isinstance(withdrawn, str) or not withdrawn.strip()
            ):
                raise FdlError("invalid fdl:withdrawn")
            try:
                number = Version.parse(raw_version)
            except ValueError as exc:
                raise FdlError(f"invalid version name: {exc}") from exc

            commit = _text("fdl:commit")
            if number in seen_versions or commit in seen_commits:
                raise FdlError(f"duplicate version or commit in version list: {number}")
            seen_versions.add(number)
            seen_commits.add(commit)
            raw_hash = entry.get("hash")
            if str(number) != raw_version or not number.is_portable():
                raise FdlError(f"invalid version name {raw_version!r}")
            if legacy:
                if previous is not None:
                    raise FdlError("legacy fdl:version after a modern release")
                highest_old = max(highest_old, number.major)
            else:
                if previous is None and highest_old >= 0 and number != Version(highest_old + 1, 0, 0):
                    raise FdlError("first modern release must be the next major version")
                if previous is not None and number <= previous:
                    raise FdlError("release numbers must increase")
                previous = number
            if "fdl:published" in entry:
                try:
                    expiration(entry["fdl:published"])
                except FdlError as exc:
                    raise FdlError("invalid fdl:published timestamp") from exc
            commit_ms(commit)
            if str(parse_uuid(commit)) != commit:
                raise FdlError("noncanonical commit ID")
            if "fdl:catalog" in entry and (not legacy or entry["fdl:catalog"] != f"catalog/{commit}/"):
                raise FdlError("invalid fdl:catalog")
            path = _text("path")
            if path != manifest_name(commit) and not (legacy and path == f"commits/{commit}.json"):
                raise FdlError(f"unsupported manifest path for commit {commit}")
            raw_expired = expiration(entry[EXPIRED]) if EXPIRED in entry else None
            if (raw_expired is None and withdrawn is None) or "hash" in entry:
                if not isinstance(raw_hash, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", raw_hash):
                    raise FdlError(f"invalid hash for version {number}, run `fdl host repair`")

            result.append(
                cls(
                    position=position,
                    number=number,
                    commit=commit,
                    package_id=version_list.get("id"),
                    package_name=version_list.get("name"),
                    path=path,
                    legacy=legacy,
                    withdrawn=withdrawn,
                    hash=raw_hash if isinstance(raw_hash, str) else None,
                    expired=raw_expired or withdrawn,
                    expiring=False,
                )
            )
        return result

    def is_active(self) -> bool:
        return self.expired is None

    @classmethod
    def latest(cls, versions: Sequence[Listed]) -> Listed:
        """The latest active version (excluding expired entries)."""
        active = [v for v in versions if v.is_active()]
        if not active:
            raise FdlError("no version is published")
        return max(active, key=lambda v: v.number)

    @classmethod
    def find(cls, versions: Sequence[Listed], name: str) -> Listed:
        """Find a version by its number, commit ID, or `latest`.

        Readers treat expired entries as unreadable versions.
        """
        if name == "latest":
            return cls.latest(versions)
        version = next(
            (v for v in versions if str(v.number) == name or v.commit == name),
            None,
        )
        if version is None:
            raise FdlError(f"no version {name}")
        if version.withdrawn is not None:
            raise FdlError(f"version {version.number} was withdrawn: {version.withdrawn}")
        if version.expired is not None:
            raise FdlError(f"version {version.number} was expired at {version.expired}")
        return version

    def has_data(self) -> None:
        """An expired version cannot be read or built on."""
        if self.withdrawn is not None:
            raise FdlError(f"version {self.number} was withdrawn: {self.withdrawn}")
        if self.expired is not None:
            raise FdlError(f"the data of version {self.number} was deleted at {self.expired}")

    def manifest(self, host: Host) -> Snapshot:
        obj = host.store.read(self.path)
        if obj is None:
            raise FdlError(f"missing published manifest {self.path}")
        from fdl import local

        return local.remote(host, self.verified(obj.bytes))

    def verified(self, data: bytes) -> dict[str, Any]:
        """Read the manifest if it matches the published SHA-256 hash and commit ID."""
        self.has_data()
        digest = f"sha256:{sha256_bytes(data)}"
        if digest != self.hash:
            raise FdlError(f"{self.path} differs from what was published (SHA-256 mismatch)")
        try:
            manifest = _legacy_manifest(data) if self.legacy else parse_manifest(data)
        except FdlError as exc:
            raise FdlError(f"invalid {self.path}: {exc}") from exc
        if manifest.get("fdl:commit") != self.commit:
            raise FdlError(f"commit mismatch in {self.path}")
        if self.package_id is not None and dataset_id(manifest) != self.package_id:
            raise FdlError("dataset id mismatch between version list and manifest")
        if self.package_name is not None and manifest.get("name") != self.package_name:
            raise FdlError("dataset name mismatch between version list and manifest")
        return manifest


def _check_id(value: Any) -> None:
    try:
        if not isinstance(value, str) or str(parse_uuid(value)) != value:
            raise ValueError
    except ValueError as exc:
        raise FdlError("invalid dataset id") from exc


def _legacy_manifest(data: bytes) -> dict[str, Any]:
    """Only an explicitly legacy index entry may opt into the historical vocabulary."""
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FdlError("invalid legacy manifest JSON") from exc
    if not isinstance(obj, dict) or any(k in obj for k in ("fdl:withdrawn", EXPIRED, "fdl:expiring")):
        raise FdlError("invalid legacy manifest")
    identity = obj.get("id", obj.get("fdl:id"))
    _check_id(identity)
    if "fdl:id" in obj and obj["fdl:id"] != identity:
        raise FdlError("legacy dataset id mismatch")
    resources = obj.get("resources")
    if not isinstance(resources, list) or not all(isinstance(r, dict) for r in resources):
        raise FdlError("invalid legacy resources")
    for resource in resources:
        if resource.get("type") == "table" or "fdl:files" in resource:
            files = resource.get("fdl:files")
            if not isinstance(files, list) or not all(isinstance(f, dict) for f in files):
                raise FdlError("legacy table requires fdl:files")
    obj["id"] = identity
    return obj


def parse_list(data: bytes) -> dict[str, Any]:
    """Parse a host's version list JSON."""
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FdlError("invalid version list: `fdl host repair` makes it again") from exc
    if not isinstance(parsed, dict):
        raise FdlError("invalid version list: `fdl host repair` makes it again")
    return parsed


def read_list(host: Host) -> tuple[Object, dict[str, Any]]:
    """Read and parse the version list from a host."""
    current = host.store.read(SOURCE)
    if current is None:
        raise FdlError(f"nothing is published on host {host.name}")
    return current, parse_list(current.bytes)


def version_list(host: Host) -> list[Listed]:
    """Read and decode all entries from a host's version list."""
    _, data = read_list(host)
    return Listed.read(data)


def latest(host: Host) -> Published | None:
    """Return the latest active version `(commit_id, snapshot)`, or None if unpublished."""
    current = host.store.read(SOURCE)
    if current is None:
        return None
    return latest_from(host, Listed.read(parse_list(current.bytes)))


def latest_from(host: Host, listed: Sequence[Listed]) -> Published:
    """Resolve a snapshot against the version list already read by the caller."""
    newest = Listed.latest(listed)
    return (newest.commit, newest.manifest(host))


def latest_commit(data: dict[str, Any]) -> str:
    """Return the commit ID with the highest active version number in a list."""
    return Listed.latest(Listed.read(data)).commit


def check_writer_identity(
    host: Host,
    index: dict[str, Any],
    listed: Sequence[Listed],
    expected: str,
    known: tuple[str, Object] | None,
    name: str,
) -> dict[str, Any] | None:
    """Under the writer lock, bind the first push and verify subsequent writes.

    A release list is not created until publish. Persist the first writer's ID
    independently so even two unpublished, table-free packages cannot mix.
    Reuse the verified latest descriptor for hash checks and version selection.
    """
    try:
        parse_uuid(expected)
    except ValueError as exc:
        raise FdlError(f"invalid dataset id: {exc}") from exc
    mismatch = f"dataset id mismatch on host {host.name}"
    if "id" in index and index["id"] != expected:
        raise FdlError(mismatch + " (version list)")

    if not isinstance(name, str) or not name or index.get("name", name) != name:
        raise FdlError(f"dataset name mismatch on host {host.name} (version list)")
    descriptor = None
    if listed:
        latest = Listed.latest(listed)
        commit_ms(latest.commit)
        obj = known[1] if known and latest.path == known[0] else host.store.read(latest.path)
        if obj is None:
            raise FdlError("missing latest manifest")
        try:
            descriptor = latest.verified(obj.bytes)
        except FdlError as exc:
            raise FdlError(f"latest manifest: {exc}") from exc
        if dataset_id(descriptor) != expected:
            raise FdlError(mismatch + " (latest manifest)")

    reservation(host.store, expected, name, create=not listed)
    return descriptor


def reservation(store: Store, dataset: str, name: str, *, create: bool = False) -> None:
    """Bind the destination even before a version exists. Never rewrite this record."""
    key = "commits/ID"
    expected = {"name": name, "id": dataset}
    obj = store.read(key)
    if obj is None:
        if not create:
            raise FdlError("missing package reservation commits/ID")
        if store.create(key, json.dumps(expected, ensure_ascii=False).encode("utf-8")):
            return
        obj = store.read(key)
        if obj is None:
            raise FdlError("missing dataset reservation after concurrent push")
    try:
        actual = json.loads(obj.bytes)
    except (UnicodeError, ValueError) as exc:
        raise FdlError("invalid package reservation (first push)") from exc
    if not isinstance(actual, dict) or actual.get("id") != dataset:
        raise FdlError("dataset id mismatch (first push)")
    if actual.get("name") != name:
        raise FdlError("dataset name mismatch (first push)")


def write_list(store: Store, current: Object | None, data: dict[str, Any]) -> bool:
    """Replace the version list. False means another writer won the race."""
    raw = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if current is None:
        return store.create(SOURCE, raw)
    return store.replace(SOURCE, raw, current.etag)


def retry_conflicts(attempt: Callable[[], T | None]) -> T:
    """Retry an operation on conditional write conflicts (when `attempt` returns None).

    Propagate transport errors and unsupported conditional writes immediately.
    Callers whose valid result may itself be None should wrap it (e.g. in a 1-tuple).
    """
    for _ in range(MAX_RETRIES + 1):
        done = attempt()
        if done is not None:
            return done
    raise FdlError(f"conditional write conflict after {MAX_RETRIES} retries")


def stored_manifest_at(store: Store, path: str) -> dict[str, Any] | None:
    """Read a commit manifest at an exact host path and parse its descriptor."""
    obj = store.read(path)
    if obj is None:
        return None
    try:
        return parse_manifest(obj.bytes)
    except FdlError as exc:
        raise FdlError(f"invalid {path}: {exc}") from exc


def stored_object(store: Store, commit_id: str) -> tuple[str, Object] | None:
    path = manifest_name(commit_id)
    obj = store.read(path)
    return (path, obj) if obj is not None else None


def stored_manifest_opt(store: Store, commit_id: str) -> dict[str, Any] | None:
    """Read a stored commit manifest if present."""
    found = stored_object(store, commit_id)
    if found is None:
        return None
    path, obj = found
    try:
        return parse_manifest(obj.bytes)
    except FdlError as exc:
        raise FdlError(f"invalid {path}: {exc}") from exc


def stored_manifest(store: Store, commit_id: str) -> dict[str, Any]:
    """Read a stored commit manifest, raising if missing."""
    manifest = stored_manifest_opt(store, commit_id)
    if manifest is None:
        raise FdlError(f"missing manifest of commit {commit_id}")
    return manifest


def check_expired(versions: Sequence[Listed], commit: Any) -> None:
    """Refuse to write while files are being deleted or to revive an expired version."""
    for version in versions:
        if version.expiring:
            raise FdlError(
                f"the data of version {version.number} is being deleted: try again later, "
                f"or run `fdl host expire {version.number} --resume --yes` if that was interrupted"
            )
    if commit is not None:
        for version in versions:
            if commit == version.commit:
                version.has_data()
                return


def bump(v: Version, level: Any) -> Version:
    """Increment a semantic version according to a diff Level (patch, minor, major)."""
    name = level.name.lower() if isinstance(level, Enum) else str(level).lower()
    if name == "major":
        return Version(v.major + 1, 0, 0)
    if name == "minor":
        return Version(v.major, v.minor + 1, 0)
    if name == "patch":
        return Version(v.major, v.minor, v.patch + 1)
    raise FdlError(f"unknown version bump level: {level!r}")


def next_versions(versions: Sequence[Listed]) -> list[Version]:
    """Return the candidate version numbers for the next release."""
    if not versions:
        return [FIRST, FIRST_MINOR]
    highest = max(v.number for v in versions)
    return [
        bump(highest, "patch"),
        bump(highest, "minor"),
        bump(highest, "major"),
    ]
