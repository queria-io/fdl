"""`fdl serve`: local static HTTP server for a published host folder."""

from __future__ import annotations

from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
from pathlib import Path
import signal
import socket
import threading
from urllib.parse import unquote, urlparse

from fdl.errors import FdlError
from fdl.host import Host
from fdl.store import LocalStore

_EXTRA_MIME_TYPES = {
    ".json": "application/json",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".parquet": "application/vnd.apache.parquet",
    ".avro": "application/avro",
    ".md": "text/markdown; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".svg": "image/svg+xml",
    ".pmtiles": "application/vnd.pmtiles",
}

_CHUNK_SIZE = 64 * 1024


def _guess_content_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in _EXTRA_MIME_TYPES:
        return _EXTRA_MIME_TYPES[ext]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def _parse_range_header(header: str, file_size: int) -> tuple[int, int] | None:
    """Parse a single HTTP byte Range header (`bytes=start-end`).

    Returns `(start, end)` inclusive, or None if the range is invalid/unsatisfiable.
    """
    if not header.startswith("bytes="):
        return None
    spec = header[len("bytes=") :].strip()
    if "," in spec or "-" not in spec:
        return None
    start_str, end_str = spec.split("-", 1)
    start_str = start_str.strip()
    end_str = end_str.strip()
    if file_size <= 0:
        return None
    try:
        if not start_str:
            # Suffix range: bytes=-N
            suffix = int(end_str)
            if suffix <= 0:
                return None
            start = max(0, file_size - suffix)
            end = file_size - 1
        else:
            start = int(start_str)
            if start < 0 or start >= file_size:
                return None
            if not end_str:
                end = file_size - 1
            else:
                end = min(int(end_str), file_size - 1)
                if end < start:
                    return None
    except ValueError:
        return None
    return start, end


class _StaticHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        ipv6: bool = False,
    ) -> None:
        self.address_family = socket.AF_INET6 if ipv6 else socket.AF_INET
        super().__init__(server_address, handler_cls)


def _make_handler(folder: Path, root: str) -> type[BaseHTTPRequestHandler]:
    resolved_folder = folder.resolve()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: object) -> None:
            pass

        def _send_common_headers(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-cache")

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.OK)
            self._send_common_headers()
            self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.send_header("Access-Control-Max-Age", "86400")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_HEAD(self) -> None:
            self._handle_read(send_body=False)

        def do_GET(self) -> None:
            self._handle_read(send_body=True)

        def _send_empty(self, status: HTTPStatus, extra: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self._send_common_headers()
            if extra:
                for k, v in extra.items():
                    self.send_header(k, v)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _handle_read(self, *, send_body: bool) -> None:
            raw_path = urlparse(self.path).path
            req_path = unquote(raw_path)

            if not req_path.startswith(root):
                if f"{req_path}/" == root:
                    self._send_empty(HTTPStatus.TEMPORARY_REDIRECT, {"Location": root})
                    return
                self._send_empty(HTTPStatus.NOT_FOUND)
                return

            rel = req_path[len(root) :].lstrip("/")
            parts = [p for p in rel.split("/") if p]
            if any(p in (".", "..") for p in parts):
                self._send_empty(HTTPStatus.NOT_FOUND)
                return

            target = resolved_folder.joinpath(*parts) if parts else resolved_folder
            try:
                resolved_target = target.resolve()
                resolved_target.relative_to(resolved_folder)
            except (OSError, ValueError):
                self._send_empty(HTTPStatus.NOT_FOUND)
                return

            # Iceberg readers request `namespaces`, whose listing is `namespaces/index.html`.
            if resolved_target.is_dir():
                index_file = resolved_target / "index.html"
                if index_file.is_file():
                    resolved_target = index_file
                else:
                    self._send_empty(HTTPStatus.NOT_FOUND)
                    return

            if not resolved_target.is_file():
                self._send_empty(HTTPStatus.NOT_FOUND)
                return

            try:
                file_size = resolved_target.stat().st_size
            except OSError:
                self._send_empty(HTTPStatus.NOT_FOUND)
                return

            content_type = _guess_content_type(resolved_target)
            range_hdr = self.headers.get("Range")
            if range_hdr is not None:
                byte_range = _parse_range_header(range_hdr, file_size)
                if byte_range is None:
                    self._send_empty(
                        HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE,
                        {"Content-Range": f"bytes */{file_size}"},
                    )
                    return
                start, end = byte_range
                length = end - start + 1
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self._send_common_headers()
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                self.send_header("Content-Length", str(length))
                self.end_headers()
                if send_body:
                    self._stream_file(resolved_target, start, length)
                return

            self.send_response(HTTPStatus.OK)
            self._send_common_headers()
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(file_size))
            self.end_headers()
            if send_body:
                self._stream_file(resolved_target, 0, file_size)

        def _stream_file(self, path: Path, offset: int, length: int) -> None:
            remaining = length
            with path.open("rb") as f:
                if offset:
                    f.seek(offset)
                while remaining > 0:
                    chunk = f.read(min(_CHUNK_SIZE, remaining))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        break
                    remaining -= len(chunk)

    return Handler


def create_server(host: Host) -> _StaticHTTPServer:
    """Validate `host` and bind a local static HTTP server without starting the loop."""
    if not isinstance(host.store, LocalStore):
        raise FdlError(f"host {host.name!r} is not a local folder")
    parsed = urlparse(host.url)
    address = parsed.hostname or ""
    if parsed.scheme != "http" or address not in ("localhost", "127.0.0.1", "::1"):
        raise FdlError(
            f"{host.url} is not on this computer, and the published files name that URL. "
            "Add a host for local use: fdl host add <FOLDER> --name local"
        )
    try:
        port = parsed.port if parsed.port is not None else 80
    except ValueError as exc:
        raise FdlError(f"invalid URL {host.url}: {exc}") from exc
    root = parsed.path or "/"
    if not root.endswith("/"):
        root += "/"
    handler_cls = _make_handler(host.store.root, root)
    try:
        return _StaticHTTPServer((address, port), handler_cls, ipv6=(address == "::1"))
    except OSError as exc:
        raise FdlError(f"cannot listen on {address}:{port}: {exc}") from exc


def serve(
    host: Host,
    ready: Callable[[], None] | None = None,
    stop_event: threading.Event | None = None,
) -> None:
    """Serve `host` until interrupted (SIGINT/SIGTERM) or `stop_event` is set.

    Calls `ready()` once the listening socket is bound and ready to accept requests.
    """
    server = create_server(host)
    is_main = threading.current_thread() is threading.main_thread()
    prev_handlers: dict[int, object] = {}

    def _shutdown_async() -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    if stop_event is not None:

        def _watch_stop() -> None:
            stop_event.wait()
            server.shutdown()

        threading.Thread(target=_watch_stop, daemon=True).start()

    if is_main:

        def _handle_signal(_sig: int, _frame: object) -> None:
            _shutdown_async()

        for sig_num in (signal.SIGINT, signal.SIGTERM):
            try:
                prev_handlers[sig_num] = signal.signal(sig_num, _handle_signal)
            except (ValueError, OSError):
                pass

    try:
        if ready is not None:
            ready()
        server.serve_forever(poll_interval=0.1)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if is_main:
            for sig_num, handler in prev_handlers.items():
                try:
                    signal.signal(sig_num, handler)  # type: ignore[arg-type]
                except (ValueError, OSError):
                    pass
