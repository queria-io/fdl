"""The version list of a host."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
import json
import os
import re
from typing import Any, TypeVar

from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.host import Host
from fdl.manifest import (
    EXPIRED,
    LocalBase,
    Published,
    Snapshot,
    commit_ms,
    dataset_id,
    manifest_name,
    parse_manifest,
)
from fdl.project import SOURCE, Project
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
    # When the version was expired, if it was.
    expired: str | None
    # Derived from the writer records, never serialized in the index.
    expiring: bool
    path: str
    hash: str | None
    package_id: str | None = None
    package_name: str | None = None

    @classmethod
    def read(cls, version_list: dict[str, Any]) -> list[Listed]:
        entries = version_list.get("resources") if isinstance(version_list, dict) else None
        if not isinstance(entries, list):
            raise FdlError("version list has no resources")
        identity = version_list.get("id")
        name = version_list.get("name")
        if not isinstance(identity, str) or not isinstance(name, str) or not name:
            raise FdlError("version list requires a dataset id and name")
        try:
            parse_uuid(identity)
        except ValueError as exc:
            raise FdlError("invalid dataset id") from exc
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

            for key in ("fdl:version", "fdl:withdrawn", "fdl:expiring"):
                if key in entry:
                    raise FdlError(f"unsupported version property {key}")
            raw_version = _text("name")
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
            if "fdl:published" in entry:
                try:
                    expiration(entry["fdl:published"])
                except FdlError as exc:
                    raise FdlError("invalid fdl:published timestamp") from exc
            commit_ms(commit)
            if _text("path") != manifest_name(commit):
                raise FdlError(f"unsupported manifest path for commit {commit}")
            raw_expired = expiration(entry[EXPIRED]) if EXPIRED in entry else None
            if raw_expired is None or "hash" in entry:
                if not isinstance(raw_hash, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", raw_hash):
                    raise FdlError(f"invalid hash for version {number}, run `fdl host repair`")

            result.append(
                cls(
                    position=position,
                    number=number,
                    commit=commit,
                    package_id=version_list.get("id"),
                    package_name=version_list.get("name"),
                    path=_text("path"),
                    hash=raw_hash if isinstance(raw_hash, str) else None,
                    expired=raw_expired,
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
        if version.expired is not None:
            raise FdlError(f"version {version.number} was expired at {version.expired}")
        return version

    def has_data(self) -> None:
        """An expired version cannot be read or built on."""
        if self.expired is not None:
            raise FdlError(f"the data of version {self.number} was deleted at {self.expired}")

    def manifest(
        self, host: Host, *, reuse: Snapshot | None = None, project: Project | None = None
    ) -> Snapshot:
        from fdl import local

        def _descriptor() -> dict[str, Any]:
            obj = host.store.read(self.path)
            if obj is None:
                raise FdlError(f"missing published manifest {self.path}")
            return self.verified(obj.bytes)

        # New package descriptors are byte-identical on disk and on the host.
        # If the listing authenticates the local copy, start pinned REST reads
        # while independently verifying the host still has the same descriptor.
        if project is not None and host.store.is_s3 and self.path == manifest_name(self.commit):
            try:
                source = local.distribution(project, self.commit)
            except (OSError, FdlError):
                source = None
            if source is not None and f"sha256:{sha256_bytes(source)}" == self.hash:
                desc = self.verified(source)
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pending = pool.submit(local.remote, host, desc, reuse=reuse)
                    _descriptor()
                    return pending.result()
        return local.remote(host, _descriptor(), reuse=reuse)

    def verified(self, data: bytes) -> dict[str, Any]:
        """Read the manifest if it matches the published SHA-256 hash and commit ID."""
        digest = f"sha256:{sha256_bytes(data)}"
        if digest != self.hash:
            raise FdlError(f"{self.path} differs from what was published (SHA-256 mismatch)")
        try:
            manifest = parse_manifest(data)
        except FdlError as exc:
            raise FdlError(f"invalid {self.path}: {exc}") from exc
        if manifest.get("fdl:commit") != self.commit:
            raise FdlError(f"commit mismatch in {self.path}")
        if self.package_id is not None and dataset_id(manifest) != self.package_id:
            raise FdlError("dataset id mismatch between version list and manifest")
        if self.package_name is not None and manifest.get("name") != self.package_name:
            raise FdlError("dataset name mismatch between version list and manifest")
        return manifest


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


def latest_from(host: Host, listed: Sequence[Listed], *, project: Project | None = None) -> Published:
    """Resolve a snapshot against the version list already read by the caller."""
    newest = Listed.latest(listed)
    return (newest.commit, newest.manifest(host, project=project))


def publication_base(host: Host, listed: Sequence[Listed], project: Project) -> Published:
    """Compare a full publish against the local HEAD only with explicit trust.

    Never reuse this result as evidence under a writer lock. Both push and
    publish still validate the remote Iceberg inventory before a new release.
    """
    from fdl import local

    newest = Listed.latest(listed)
    if (
        os.environ.get("FDL_REUSE_LOCAL_SNAPSHOT") == "1"
        and not newest.expiring
        and newest.path == manifest_name(newest.commit)
        and newest.commit == project.head()
        and local.present(project, newest.commit)
    ):
        folder = project.commit_dir(newest.commit)
        if (folder / "catalog").is_dir() and not (folder / "published.json").exists():
            obj = host.store.read(newest.path)
            if obj is None:
                raise FdlError(f"missing published manifest {newest.path}")
            descriptor = newest.verified(obj.bytes)
            if local.distribution(project, newest.commit) == obj.bytes:
                snapshot = project.commit_manifest(newest.commit)
                # The exact local source bytes were checked above. Opening
                # the snapshot restores physical fields and the writer-only
                # recovery record, neither of which is in the public JSON.
                return LocalBase(newest.commit, snapshot)
            return newest.commit, local.remote(host, descriptor)
    return latest_from(host, listed, project=project)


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
    *,
    verified: tuple[Listed, Snapshot] | None = None,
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
        # Only the exact listing entry verified by this lock holder can
        # supply the latest descriptor. Still check the host reservation.
        if verified is not None and verified[0] == latest:
            descriptor = verified[1].descriptor
        else:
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
