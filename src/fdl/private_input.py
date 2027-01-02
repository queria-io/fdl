"""Give DuckDB's Iceberg scanner a read-only, package-scoped filesystem."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import uuid
import weakref

import httpx
from fsspec import AbstractFileSystem
from fsspec.spec import AbstractBufferedFile

from fdl import http_auth, local, manifest
from fdl.errors import FdlError
from fdl.host import Host
from fdl.sql import sql_ident, sql_string
from fdl.store import LocalStore


class _RangeFile(AbstractBufferedFile):
    def _fetch_range(self, start, end):
        return self.fs.read_range(self.path, start, end)


class _Target(local.Target):
    def __init__(self, folder: Path, store: LocalStore, urls: dict[str, str]):
        super().__init__(folder, store, local.ProjectInputs())
        self.urls = urls

    def data_url(self, path: str) -> str:
        http_auth.check_url_key(path)
        return self.urls[path]


class PrivateInput(AbstractFileSystem):
    # Never share credentials or cached file handles across connections.
    cachable = False

    def __init__(
        self, name: str, root: str, descriptor: dict,
        register: Callable[[PrivateInput], dict[str, str]] | None = None,
    ):
        super().__init__()
        self.protocol = "fdl" + uuid.uuid4().hex
        self.prefix = self.protocol + "://"
        self.name = name
        self.root = root
        scope = http_auth.Scope.dependency(name)
        self.timestamp = datetime.fromtimestamp(
            manifest.commit_ms(descriptor["fdl:commit"]) / 1000, timezone.utc
        )
        snap = local.load(root, descriptor, lambda key: http_auth.fetch(root, key, scope))
        self.views = [manifest.qualified(r["name"]) for r in manifest.tables(snap.descriptor)]
        self.sizes = {
            data.file.path: data.file.require_bytes()
            for files in snap.tables.values() for data in files
        }
        # Bind credentials now. Reusing the alias in a different project must
        # never send that project's new environment token to this connection.
        self._headers = {key: http_auth.request_headers(root, key, scope) for key in self.sizes}
        self._client = httpx.Client(timeout=60, follow_redirects=False)
        weakref.finalize(self, self._client.close)

        # DuckDB resolves Avro paths on disk. Only derived metadata and delete
        # vectors live here, for the lifetime of the registered filesystem.
        self.tmp = tempfile.TemporaryDirectory(prefix="fdl-input-")
        folder = Path(self.tmp.name)
        store = LocalStore(folder)
        host = Host("input", folder.as_posix() + "/", store)
        urls = register(self) if register else {key: self.prefix + key for key in self.sizes}
        local.rebase_tables(host, snap, _Target(folder, store, urls))

    def modified(self, path):
        return self.timestamp

    def info(self, path, **kwargs):
        key = path.removeprefix(self.prefix)
        if key not in self.sizes:
            raise FileNotFoundError(path)
        return dict(name=path, type="file", size=self.sizes[key])

    def open(self, path, mode="rb", **kwargs):
        if mode != "rb":
            raise PermissionError("read-only input")
        key = path.removeprefix(self.prefix)
        # Buffered files can outlive DuckDB's handles through cache cycles.
        # The registered filesystem owns the session, never the reverse.
        return _RangeFile(weakref.proxy(self), key, size=self.info(path)["size"], cache_type="none")

    def read_range(self, key, start, end):
        if key not in self.sizes:
            raise FileNotFoundError(key)
        try:
            headers = httpx.Headers(self._headers[key])
            headers.update({"Range": f"bytes={start}-{end - 1}", "Accept-Encoding": "identity"})
            with self._client.stream("GET", self.root + key, headers=headers) as r:
                if r.status_code == 206:
                    expected = f"bytes {start}-{end - 1}/{self.sizes[key]}"
                    if r.headers.get("content-range") != expected:
                        raise FdlError("invalid Content-Range")
                elif r.status_code != 200 or start or end != self.sizes[key]:
                    raise FdlError(f"{self.name}: expected a byte range, received HTTP {r.status_code}")
                data = r.read()
        except (httpx.HTTPError, ValueError) as exc:
            raise FdlError(f"{self.name}: cannot read private data ({type(exc).__name__})") from None
        if len(data) != end - start:
            raise FdlError(f"{self.name}: incomplete byte range")
        return data

    def view_sql(self) -> Iterator[str]:
        catalog = sql_ident(self.name)
        for qualified in self.views:
            schema, name = qualified.split(".", 1)
            namespace = f"{catalog}.{sql_ident(schema)}"
            yield f"CREATE SCHEMA IF NOT EXISTS {namespace}"
            path = sql_string(f"{Path(self.tmp.name).as_posix()}/{qualified}/metadata/v1.metadata.json")
            yield f"CREATE VIEW {namespace}.{sql_ident(name)} AS SELECT * FROM iceberg_scan({path})"
