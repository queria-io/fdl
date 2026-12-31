"""A credential scoped to a path is not sent to another path of the same host."""

import http.server
import threading

import pytest

from fdl import http_auth, upstream
from fdl.errors import FdlError


@pytest.mark.parametrize(
    "path", ["/team-a/../evil/x", "/team-a/%2e%2E/evil/x", "/team-a/./../evil/x", "/team-a/..\\evil/x"]
)
def test_dot_segments_match_no_prefix(path: str) -> None:
    assert http_auth.match_prefix(f"https://h.example.org{path}", "https://h.example.org/team-a") is None
    with pytest.raises(FdlError, match="path segments"):
        upstream.validate_url(f"https://h.example.org{path}", "fdl:dependencies/x")


def test_redirect_through_dot_segments_drops_the_credential() -> None:
    seen: list[tuple[str, str | None]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append((self.path, self.headers.get("Authorization")))
            if self.path == "/team-a/x":
                self.send_response(302)
                self.send_header("Location", f"{base}/team-a/../evil/x")
            else:
                self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    base = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        auth = http_auth.ResolvedAuth("bearer", token="dummy")
        http_auth.get_with_auth(f"{base}/team-a/x", auth, f"{base}/team-a/")
    finally:
        server.shutdown()
        server.server_close()
    assert seen == [("/team-a/x", "Bearer dummy"), ("/evil/x", None)]
