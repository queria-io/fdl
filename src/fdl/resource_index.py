"""Resolve the ordinary Iceberg table fdl.resources into immutable file references."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
import os
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import duckdb
import pyroaring

from fdl import checksum, disk, documents, manifest
from fdl.errors import FdlError
from fdl.file_resources import INDEX_COLUMNS, INDEX_TABLE as TABLE
from fdl.project import Project
from fdl.store import S3Store, Store

SELECT = 'name, path, mediatype, "bytes", "hash"'


def _validate(rows: Iterable[tuple[Any, ...]], desc: dict[str, Any]) -> list[manifest.StoredFile]:
    def canonical(name: str) -> str:
        return unicodedata.normalize("NFC", name).casefold()

    names = {canonical(r["name"]) for r in desc["resources"]}
    unique: dict[str, manifest.StoredFile] = {}
    for name, path, media, size, digest in rows:
        if not isinstance(name, str) or not name or "\\" in name or any(
            p in ("", ".", "..") for p in name.split("/")
        ) or any(ord(c) < 32 for c in name):
            raise FdlError(f"invalid resource name: {name!r}")
        if canonical(name) in names:
            raise FdlError(f"duplicate resource name: {name}")
        names.add(canonical(name))
        hex_hash = checksum.named(path) if isinstance(path, str) else None
        if (not hex_hash or digest != f"sha256:{hex_hash}" or type(size) is not int or size < 0
                or not isinstance(media, str) or not media or not media.isprintable()):
            raise FdlError(f"invalid file metadata in {TABLE}: {name}")
        entry = manifest.StoredFile(path, size, digest, media)
        if unique.setdefault(path, entry).bytes != size:
            raise FdlError(f"conflicting resource sizes: {path}")
    return list(unique.values())


def _batches(cursor: duckdb.DuckDBPyConnection) -> Iterator[tuple[Any, ...]]:
    while batch := cursor.fetchmany(8192):
        yield from batch


def working(project: Project, desc: dict[str, Any], sources: Any, store: Store | None = None) -> None:
    table = next((t for t in manifest.tables(desc) if t["name"] == TABLE), None)
    if table is None:
        return
    source = sources.of(table)
    try:
        relation = source.relation(table)
        rows = source.db.execute(f"SELECT * FROM {relation}")
        if [(d[0], str(d[1])) for d in rows.description] != list(INDEX_COLUMNS.items()):
            raise FdlError(f"unexpected schema for {TABLE}")
        entries = _validate(_batches(rows), desc)
    except duckdb.Error as exc:
        raise FdlError(f"invalid {TABLE}: {exc}") from exc
    root = project.root.resolve()
    for entry in entries:
        cache = documents.local(project, entry.path)
        # An ancestor of the workspace itself may be a symlink (e.g. macOS /var).
        if cache.is_symlink() or cache.resolve() != root / cache.relative_to(project.root):
            raise FdlError(f"unsafe resource cache path: {cache}")
        if not cache.is_file() and store and store.matches(entry.path, entry.hash, entry.bytes):
            continue
        if (not cache.is_file() or cache.stat().st_size != entry.bytes
                or f"sha256:{disk.sha256_file(cache)}" != entry.hash):
            raise FdlError(f"missing or corrupt resource: {entry.path}")


def frozen(snap: manifest.Snapshot, read: Callable[[str], bytes | None]) -> None:
    """Use only verified snapshot data. Never dereference arbitrary paths from rows."""
    if TABLE not in snap.tables:
        return

    def rows() -> Iterator[tuple[Any, ...]]:
        with TemporaryDirectory() as tmp, duckdb.connect(config={"threads": 1}) as db:
            for i, df in enumerate(snap.tables[TABLE]):
                file = Path(tmp) / f"{i}.parquet"
                raw = read(df.file.path)
                if (raw is None or len(raw) != df.file.bytes or
                        f"sha256:{disk.sha256_bytes(raw)}" != df.file.hash):
                    raise FdlError(f"missing or corrupt {TABLE} data: {df.file.path}")
                if df.vector is None and (df.deletes or df.vector_rows):
                    raise FdlError("missing resource deletion vector")
                deleted = pyroaring.BitMap64.deserialize(df.vector[8:-4]) if df.vector else set()
                file.write_bytes(raw)
                cursor = db.execute(f"SELECT {SELECT}, file_row_number FROM read_parquet(?, file_row_number=true)", [str(file)])
                count = 0
                for row in _batches(cursor):
                    count += 1
                    if row[-1] not in deleted:
                        yield row[:-1]
                if count != df.row_count():
                    raise FdlError(f"inconsistent resource row count: {df.file.path}")

    try:
        snap.indexed = _validate(rows(), snap.descriptor)
    except duckdb.Error as exc:
        raise FdlError(f"cannot read {TABLE}: {exc}") from exc


def from_store(snap: manifest.Snapshot, store: Store) -> None:
    def read(key: str) -> bytes | None:
        obj = store.read(key)
        return obj.bytes if obj is not None else None
    frozen(snap, read)


def verify_published(snap: manifest.Snapshot, store: Store) -> None:
    """Size alone cannot catch a corrupted object at a content address."""
    if not snap.indexed:
        return

    def verify(entry: manifest.StoredFile) -> None:
        recorded = checksum.recorded(store, entry.path) if isinstance(store, S3Store) else None
        actual = f"sha256:{recorded}" if recorded else store.hash(entry.path)
        if actual != entry.hash:
            raise FdlError(f"missing or corrupt resource: {entry.path}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        for start in range(0, len(snap.indexed), 256):
            list(pool.map(verify, snap.indexed[start:start + 256]))


def restore_cache(project: Project, snap: manifest.Snapshot, store: Store) -> None:
    """Restore content-addressed objects, never arbitrary checkout paths from the table."""
    if not snap.indexed:
        return
    with TemporaryDirectory(dir=project.root / ".fdl") as tmp:
        for entry in snap.indexed:
            cache = documents.local(project, entry.path)
            if cache.is_symlink() or cache.resolve() != cache.absolute():
                raise FdlError(f"unsafe resource cache path: {cache}")
            obj = store.read(entry.path)
            if (obj is None or len(obj.bytes) != entry.bytes or
                    f"sha256:{disk.sha256_bytes(obj.bytes)}" != entry.hash):
                raise FdlError(f"missing or corrupt resource: {entry.path}")
            cache.parent.mkdir(parents=True, exist_ok=True)
            staged = Path(tmp) / "resource"
            staged.write_bytes(obj.bytes)
            os.replace(staged, cache)
