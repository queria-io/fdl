"""Copy the version a dataset's default branch holds to another store.

This is what the Mirrors guide describes, in one call: the files the version
reaches that the copy lacks, then the version's own files, then the refs, so
that a reader of the copy never follows a ref to a version that is not all there.
Versions and data files never change, so running it again copies only what is new.
"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from . import diff as diffs
from . import layout, objects, refs, repo
from .store import Store, is_conflict
from .stores import StoreError


@dataclass(frozen=True)
class Mirrored:
    version: str
    #: Keys written to the copy
    copied: list[str]
    #: Data files and assets that were there already
    skipped: int
    #: Keys deleted by `prune`
    deleted: list[str]


class _Pace:
    """Spaces requests to the origin out, so a copy stays under its rate limit."""

    def __init__(self, per_minute: float) -> None:
        if per_minute <= 0:
            raise repo.RepoError("per_minute has to be above 0")
        self.gap = 60.0 / per_minute
        self.next = time.monotonic()

    def wait(self) -> None:
        now = time.monotonic()
        at = max(self.next, now)
        self.next = at + self.gap
        time.sleep(at - now)


#: Tries for one file before the copy stops. A copy of many files over HTTP
#: meets a dropped connection or a busy host now and then.
ATTEMPTS = 5


def _transient(exc: Exception) -> bool:
    """A failure that may not happen again: no answer, a dropped connection, 429 or 5xx."""
    if isinstance(exc, StoreError):
        return exc.status is None or exc.status == 429 or exc.status >= 500
    return isinstance(exc, OSError)


def _download(store: Store, key: str, path: Path, *, wait: Callable[[float], None] = time.sleep) -> None:
    """The object in ``path``, streamed when the store can, so a large file is not held in memory.

    Tries again after a transient failure, waiting 2, 4, 8 and 16 seconds.
    """
    download = getattr(store, "download", None)
    for attempt in range(1, ATTEMPTS + 1):
        try:
            if download is not None:
                download(key, path)
            else:
                path.write_bytes(store.get(key))
            return
        except Exception as exc:  # noqa: BLE001 - stores raise their own types
            if attempt == ATTEMPTS or not _transient(exc):
                raise
            wait(2.0**attempt)


def _put_file(dest: Store, key: str, path: Path) -> bool:
    """Write the file unless it is there. Names of data files and assets never change, so there is enough."""
    try:
        dest.put_file(key, path, if_none_match="*")
    except Exception as exc:  # noqa: BLE001 - stores raise their own types
        if is_conflict(exc):
            return False
        raise
    return True


def _put(dest: Store, key: str, data: bytes) -> bool:
    try:
        dest.put(key, data, if_none_match="*")
    except Exception as exc:  # noqa: BLE001 - stores raise their own types
        if is_conflict(exc):
            return False
        raise
    return True


def _checked(key: str, data: bytes, sha256: str) -> bytes:
    if hashlib.sha256(data).hexdigest() != sha256:
        raise repo.RepoError(f"{key} does not match the sha256 its version.json records")
    return data


def mirror(
    origin: Store,
    dest: Store,
    *,
    per_minute: float = 200,
    prune: bool = False,
    setup: Iterable[str] = (),
    log: Callable[[str], None] = lambda line: None,
) -> Mirrored:
    """Copy what the origin's default branch holds to ``dest``, which may be empty.

    ``per_minute`` limits requests for files to the origin. ``prune`` deletes
    files in the copy that the copied version does not read, other versions
    included. ``setup`` runs before DuckDB reads the asset columns, as in `fdl gc`.
    """
    config = repo.read_config(origin)
    version = repo.readable(origin)
    index = diffs.indexed(origin, version)
    if index is None:
        raise repo.RepoError(f"{version.id} has no tables.json")
    branch, _ = refs.resolve(origin)
    pace = _Pace(per_minute)

    data = sorted(config.data_dir + path for path in repo._named_files(index))
    assets: list[str] = []
    columns = objects.indexed_asset_columns(index)
    if columns:
        with tempfile.TemporaryDirectory() as tmp:
            pace.wait()
            local = repo._fetch_catalog(origin, version, Path(tmp))
            if local is None:
                raise repo.RepoError(f"{version.id} has no metadata to read the assets from")
            values = objects.asset_values(local, columns, data_path=repo.data_url(origin), setup=setup)
            assets = sorted(objects.asset_key(sha256) for sha256 in values)

    copied: list[str] = []
    skipped = 0
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "file"
        for key in [*data, *assets]:
            if dest.head(key) is not None:
                skipped += 1
                continue
            pace.wait()
            _download(origin, key, scratch)
            if _put_file(dest, key, scratch):
                copied.append(key)
                log(f"copied {key}")
            scratch.unlink()

    # The version's files, version.json last
    folder = layout.version_dir(version.id)
    metadata = layout.version_metadata(version)
    for key, sha256 in (
        (folder + layout.TABLES, version.tables.sha256 if version.tables else None),
        (metadata, version.metadata.sha256),
    ):
        pace.wait()
        data_ = origin.get(key)
        if _put(dest, key, _checked(key, data_, sha256) if sha256 else data_):
            copied.append(key)
            log(f"copied {key}")
    pace.wait()
    record = layout.version_record(version.id)
    if _put(dest, record, origin.get(record)):
        copied.append(record)
        log(f"copied {record}")

    pace.wait()
    if _put(dest, layout.CONFIG, origin.get(layout.CONFIG)):
        copied.append(layout.CONFIG)
    elif repo.read_config(dest).data_dir != config.data_dir:
        raise repo.RepoError("the copy has another data_dir than the origin")

    # Refs last: the default branch moves to the version, then HEAD and refs.json
    expected = refs.read(dest, branch)
    if expected is None or expected.target != version.id:
        refs.write(dest, branch, version.id, expected=expected)
        copied.append(branch)
        log(f"moved {branch} to {version.id}")
    refs.write_head(dest, branch)
    repo.update_refs_index(dest)

    deleted: list[str] = []
    if prune:
        kept = {*data, *assets}
        own = layout.version_dir(version.id)
        for prefix in (config.data_dir, layout.ASSETS_DIR, "versions/"):
            deleted += [k for k in dest.list(prefix) if k not in kept and not k.startswith(own)]
        dest.delete(deleted)
    return Mirrored(version=version.id, copied=copied, skipped=skipped, deleted=deleted)

