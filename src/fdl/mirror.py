"""Mirror one release. Keep published objects and build separate offline Iceberg tables."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import time
from typing import BinaryIO
from urllib.parse import urlsplit
import uuid

import httpx

from fdl import disk, http_auth, local, manifest, rest, table
from fdl.errors import FdlError
from fdl.host import Host, root_url
from fdl.project import SOURCE, identifier
from fdl.store import LocalStore, RETRIES
from fdl.versions import Listed, parse_list


def _path(root: Path, key: str) -> Path:
    http_auth.check_url_key(key)
    current = root
    for part in key.split("/"):
        if ":" in part or part.endswith((".", " ")):
            raise FdlError(f"invalid mirror key {key!r}")
        current /= part
        if current.is_symlink():
            raise FdlError(f"symlink in mirror path {key!r}")
    if not current.resolve().is_relative_to(root):
        raise FdlError(f"path outside mirror: {key!r}")
    return current


class _Remote:
    """One shared request schedule, including metadata fetches and retries."""

    def __init__(self, client: httpx.Client, root: str, interval_ms: int):
        self.client = client
        self.root = root
        self.source = disk.from_file_url(root)
        self.lock = threading.Lock()
        self.next_request = 0.0
        self.interval = interval_ms / 1000

    def get(self, key: str, dest: BinaryIO, size: int | None = None) -> bool:
        http_auth.check_url_key(key)
        if self.source is not None:
            path = _path(self.source.resolve(), key)
            if not path.is_file():
                return False
            with path.open("rb") as stream:
                shutil.copyfileobj(stream, dest)
            return True

        url = self.root + key
        headers = http_auth.request_headers(self.root, key)
        for attempt in range(RETRIES + 1):
            if attempt:
                time.sleep(2 ** (attempt - 1))
                dest.seek(0)
                dest.truncate()
            with self.lock:
                delay = self.next_request - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                self.next_request = time.monotonic() + self.interval
            try:
                with self.client.stream("GET", url, headers=headers) as response:
                    if response.status_code == 404:
                        return False
                    if response.status_code in (408, 429, 500, 502, 503, 504) and attempt < RETRIES:
                        continue
                    if response.status_code != 200:
                        raise FdlError(f"HTTP {response.status_code} reading {key}")
                    for chunk in response.iter_bytes():
                        if size is not None and dest.tell() + len(chunk) > size:
                            raise FdlError(f"wrong size: {key}")
                        dest.write(chunk)
                    return True
            except httpx.HTTPError:
                if attempt == RETRIES:
                    raise FdlError(f"cannot download {key}") from None
        raise AssertionError("unreachable")

    def read(self, key: str) -> bytes:
        buf = io.BytesIO()
        if not self.get(key, buf):
            raise FdlError(f"missing {key}")
        return buf.getvalue()


def _copy(remote: _Remote, root: Path, staging: Path, obj: manifest.StoredFile) -> None:
    key = obj.path
    dest = _path(root, key)
    size = obj.require_bytes()

    def matches(path: Path) -> bool:
        return path.stat().st_size == size and "sha256:" + disk.sha256_file(path) == obj.hash

    if dest.is_file() and obj.hash and matches(dest):
        return
    with tempfile.NamedTemporaryFile(dir=staging, delete=False) as stream:
        temp = Path(stream.name)
        if not remote.get(key, stream, size):
            raise FdlError(f"missing {key}")
    if temp.stat().st_size != size or (obj.hash and not matches(temp)):
        raise FdlError(f"size or SHA-256 mismatch: {key}")
    temp.replace(_path(root, key))


def _install(root: Path, source: Path, prefix: str = "") -> None:
    for path in source.rglob("*"):
        if path.is_file():
            dest = _path(root, prefix + path.relative_to(source).as_posix())
            dest.parent.mkdir(parents=True, exist_ok=True)
            path.replace(dest)


class _OfflineTarget(local.Target):
    # DuckDB treats percent escapes in file URLs as literal filename characters.
    def data_url(self, path: str) -> str:
        return disk.slashed(_path(self.root, path))


def _offline(root: Path, snap: manifest.Snapshot, commit: str) -> None:
    """Generate local references from verified inputs, without modifying the public catalog."""
    output = _path(root, f".fdl-mirror/{commit}")
    target = _OfflineTarget(root, LocalStore(root), local.ProjectInputs())
    ns = uuid.UUID(snap.descriptor["id"])
    language = manifest.default_language(snap.descriptor)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        host = Host("mirror", disk.slashed(output) + "/", LocalStore(Path(tmp)))
        for resource in manifest.tables(snap.descriptor):
            name = resource["name"]
            qualified = manifest.qualified(name)
            table.write_table(
                host,
                manifest.commit_ms(commit),
                resource,
                language,
                qualified,
                uuid.uuid5(ns, name),
                target,
                manifest.scan(snap.tables, name),
            )
        _install(root, Path(tmp), f".fdl-mirror/{commit}/")


def _run(remote: _Remote, root: Path, version: str, staging: Path) -> dict:
    listing = parse_list(remote.read(SOURCE))
    selected = Listed.find(Listed.read(listing), version)
    commit = selected.commit
    manifest.commit_ms(commit)
    if selected.expiring or selected.path not in (
        manifest.manifest_name(commit),
        manifest.legacy_manifest_name(commit),
    ):
        raise FdlError("expiring version or unsupported manifest path")
    raw = remote.read(selected.path)
    descriptor = selected.verified(raw)
    dataset = manifest.dataset_id(descriptor)
    if not dataset or listing.get("id", dataset) != dataset:
        raise FdlError("dataset ID mismatch")
    for resource in manifest.tables(descriptor):
        name = resource.get("name")
        if (
            not isinstance(name, str)
            or name.count(".") > 1
            or not all(identifier(p) for p in manifest.qualified(name).split("."))
        ):
            raise FdlError("invalid mirror table name")

    store = LocalStore(root)
    state = _path(root, ".fdl-mirror/dataset")
    if state.exists() and state.read_text() != dataset:
        raise FdlError("different dataset in mirror")
    if not state.exists() and any(p.name != ".fdl-mirror" for p in root.iterdir()):
        raise FdlError("expected an empty folder or a previous FDL mirror")
    store.replace(".fdl-mirror/dataset", dataset.encode(), None)

    # Keep unverified metadata outside the active snapshot until local.load has
    # validated its references and every required file has arrived.
    stage = LocalStore(staging)

    def save(key: str, data: bytes) -> None:
        _path(root, key)
        stage.replace(key, data, None)

    def fetch(key: str) -> bytes:
        data = remote.read(key)
        save(key, data)
        return data

    snap = local.load(remote.root, descriptor, fetch)
    entries: dict[str, manifest.StoredFile] = {}
    objects = manifest.document_files(snap.descriptor)
    for tbl in manifest.tables(snap.descriptor):
        objects.extend(manifest.table_files(snap.tables, tbl))
    for obj in objects:
        if not obj.path.startswith(("tables/", "profiles/", "assets/")):
            raise FdlError(f"unsupported mirror object {obj.path}")
        previous = entries.setdefault(obj.path, obj)
        if previous.bytes != obj.bytes or previous.hash != obj.hash:
            raise FdlError(f"conflicting references: {obj.path}")

    # Legacy scans do not need a catalog. Preserve the published metadata when present.
    catalog = rest.Catalog()
    for tbl in manifest.tables(descriptor):
        name = manifest.qualified(tbl["name"])
        schema, ident = name.split(".", 1)
        if "fdl:files" in tbl:
            response_key = f"rest/{commit}/v1/namespaces/{schema}/tables/{ident}"
            buf = io.BytesIO()
            if not remote.get(response_key, buf):
                continue
            save(response_key, buf.getvalue())
            for key, _ in table.table_keys(f"catalog/{commit}/{name}", snap.tables[tbl["name"]]):
                fetch(key)
        catalog.add(name, "", None)
    for path, value in catalog.responses(lambda key: f"{key}/index.html"):
        if path.endswith("/index.html") or path == "config":
            save(f"rest/{commit}/v1/{path}", json.dumps(value).encode())

    # On Windows, resolving a missing path can race with another worker
    # creating its parents. Establish the directory tree before downloads.
    for key in entries:
        _path(root, key).parent.mkdir(parents=True, exist_ok=True)

    pool = ThreadPoolExecutor(max_workers=8)
    try:
        list(pool.map(lambda obj: _copy(remote, root, staging, obj), entries.values()))
    finally:
        pool.shutdown(cancel_futures=True)
    _offline(root, snap, commit)
    save(selected.path, raw)
    _install(root, staging)
    listing["resources"] = [listing["resources"][selected.position]]
    _path(root, SOURCE)
    store.replace(SOURCE, json.dumps(listing, ensure_ascii=False, indent=2).encode(), None)
    return {"commit": commit, "files": len(entries)}


def mirror(url: str, directory: Path, version: str = "latest", interval_ms: int = 250) -> dict:
    root = root_url(url)
    parsed = urlsplit(root)
    if parsed.query or parsed.fragment or parsed.username is not None or interval_ms < 0:
        raise FdlError("expected a plain dataset URL and non-negative request interval")
    directory.mkdir(parents=True, exist_ok=True)
    folder = directory.resolve()
    control = _path(folder, ".fdl-mirror")
    control.mkdir(exist_ok=True)
    # An OS-backed transaction lock also releases on a hard process exit.
    lock = sqlite3.connect(_path(folder, ".fdl-mirror/lock.db"), timeout=0)
    try:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise FdlError(f"cannot lock mirror: {exc}") from exc
        with httpx.Client(follow_redirects=False, timeout=60) as client:
            remote = _Remote(client, root, interval_ms)
            with tempfile.TemporaryDirectory(dir=control) as tmp:
                return _run(remote, folder, version, Path(tmp))
    finally:
        lock.close()
