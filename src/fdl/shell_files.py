"""Expose pinned Parquet ranges to one local DuckDB CLI process."""

from __future__ import annotations

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import re
import secrets
from threading import Thread
from typing import TYPE_CHECKING

from fdl.errors import FdlError

if TYPE_CHECKING:
    from fdl.private_input import PrivateInput


@contextmanager
def serve_ranges():
    """Issue an opaque URL for each verified file. Never accept upstream URLs."""
    files: dict[str, tuple[PrivateInput, str]] = {}

    class Handler(BaseHTTPRequestHandler):
        timeout = 15

        def log_message(self, *args):
            pass  # Local URLs grant read access for the lifetime of the shell.

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            item = files.get(self.path)
            if self.headers.get("Host") != address or item is None:
                self.send_error(404)
                return
            source, key = item
            size = source.sizes[key]
            start, end = 0, size
            ranged = self.headers.get("Range")
            if ranged is not None:
                match = re.fullmatch(r"bytes=([0-9]{1,20})-([0-9]{0,20})", ranged)
                if not match:
                    self.send_error(416)
                    return
                start = int(match[1])
                if match[2]:
                    end = min(size, int(match[2]) + 1)
                if start >= end:
                    self.send_error(416)
                    return
            # Fetch the first chunk before promising a successful response.
            def chunk(offset):
                return source.read_range(key, offset, min(offset + 4 * 1024 * 1024, end))

            try:
                data = chunk(start) if self.command == "GET" and start < end else b""
            except (FdlError, OSError):
                self.send_error(502, "Private input read failed")
                return
            self.send_response(206 if ranged else 200)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(end - start))
            if ranged:
                self.send_header("Content-Range", f"bytes {start}-{end - 1}/{size}")
            self.end_headers()
            if self.command == "GET":
                try:
                    while data:
                        self.wfile.write(data)
                        start += len(data)
                        data = chunk(start) if start < end else b""
                except (FdlError, OSError):
                    # A short response fails the read without disclosing remote headers.
                    self.close_connection = True

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        address = f"127.0.0.1:{server.server_port}"

        def register(source: PrivateInput) -> dict[str, str]:
            urls = {}
            for key in source.sizes:
                path = "/" + secrets.token_urlsafe(32) + ".parquet"
                files[path] = (source, key)
                urls[key] = f"http://{address}{path}"
            return urls

        worker = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            yield register
        finally:
            server.shutdown()
            worker.join()
            files.clear()
