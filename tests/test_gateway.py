"""Token-only path-style S3 with conditional updates and no bucket listing."""

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace

import pytest

from fdl import gateway
from fdl.errors import FdlError
from test_v2_features import fdl, run


def test_gateway_publication(tmp_path: Path) -> None:
    objects = {}
    puts = []
    fail = "before"
    prefix = "/datasets/acme/shop/"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def handle_object(self):
            if (not self.path.startswith(prefix) or "?" in self.path
                    or self.headers.get("x-amz-security-token") != "test-token"
                    or self.headers.get("Authorization")):
                self.send_error(403)
                return
            key = self.path[len(prefix):]
            data = objects.get(key)
            tag = f'"{hashlib.sha256(data).hexdigest()}"' if data is not None else None
            if self.command == "PUT":
                match = self.headers.get("If-Match")
                if (match and match != tag) or (self.headers.get("If-None-Match") and tag):
                    self.send_error(412)
                    return
                body = self.rfile.read(int(self.headers["content-length"]))
                if key == "datapackage.json":
                    if not (match if tag else self.headers.get("If-None-Match") == "*"):
                        self.send_error(400)
                        return
                    if fail == "before":
                        self.send_error(403)
                        return
                puts.append(key)
                objects[key] = body
                data = b""
                if key == "datapackage.json" and fail == "after":
                    self.send_error(403)
                    return
            if data is None:
                self.send_error(404)
                return
            self.send_response(200)
            if tag:
                self.send_header("ETag", tag)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command == "GET":
                self.wfile.write(data)

        do_HEAD = do_PUT = do_GET = handle_object

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = {
                "FDL_REGISTRY": f"http://127.0.0.1:{server.server_port}/datasets/",
                "FDL_TOKEN": "test-token",
                "AWS_ACCESS_KEY_ID": "unused", "AWS_SECRET_ACCESS_KEY": "unused",
                "AWS_SESSION_TOKEN": "unused",
                "AWS_ENDPOINT_URL": "http://127.0.0.1:1",
            }
            fdl(tmp_path, ["init", "--name", "shop"])
            fdl(tmp_path, ["host", "add", "--gateway", "acme/shop"], env)
            assert "test-token" not in (tmp_path / ".fdl/config.json").read_text()
            pdf = tmp_path / "sample.pdf"
            pdf.write_bytes(b"%PDF-1.4\nfirst")
            fdl(tmp_path, ["add", "--files", pdf.name])
            err = run(tmp_path, ["publish"], env)
            assert err.returncode and "test-token" not in err.stderr
            assert "releases/1.0.0.json" in objects, err.stderr
            assert "gateway publication failed (HTTP 403)" in err.stderr
            assert "store must support" not in err.stderr
            assert "datapackage.json" not in objects
            cid = (tmp_path / ".fdl/HEAD").read_text().strip()
            assert "fdl publish " + cid in err.stderr
            wrong = run(tmp_path, ["publish", cid, "--minor"], env)
            assert "gateway reservation differs" in wrong.stderr
            assert "releases/0.1.0.json" not in objects
            fail = "after"
            assert run(tmp_path, ["publish", cid], env).returncode
            first = objects["datapackage.json"]
            fail = None
            before = len(puts)
            assert "1.0.0" in fdl(tmp_path, ["publish", cid], env)
            assert objects["datapackage.json"] == first
            assert [k for k in puts[before:] if not k.startswith(".")] == ["datapackage.json"]
            pdf.write_bytes(b"%PDF-1.4\nsecond")
            fdl(tmp_path, ["add", "--files", pdf.name, "--replace"])
            fdl(tmp_path, ["publish"], env)
            versions = json.loads(objects["datapackage.json"])["resources"]
            assert len(versions) == 2 and versions[0]["fdl:commit"] == cid
            assert [k for k in puts if not k.startswith(".")][-1] == "datapackage.json"
            assert json.loads(objects[".fdl-publish.lock"])["owner"] is None
            fdl(tmp_path, ["restore", "1.0.0", "-m", "recover first PDF"], env)
            fdl(tmp_path, ["publish"], env)
            assert len(json.loads(objects["datapackage.json"])["resources"]) == 3
        finally:
            server.shutdown()
            thread.join()


def test_gateway_credentials(tmp_path, monkeypatch):
    url = "https://gateway.example/datasets/team/shop/"
    creds = tmp_path / "credentials.toml"
    monkeypatch.setenv("FDL_CREDENTIALS_FILE", str(creds))
    monkeypatch.setenv("FDL_REGISTRY", "https://gateway.example/datasets2/")
    monkeypatch.setenv("FDL_TOKEN", "wrong-scope")
    with pytest.raises(FdlError, match="requires a token"):
        gateway.authorize(url)
    helper = [sys.executable, "-c", "print('helper-token')"]
    creds.write_text(f'["{url}"]\ncredential_process = {json.dumps(helper)}\n')
    creds.chmod(0o600)
    auth = gateway.authorize(url)
    req = SimpleNamespace(headers={}, url=url + "commits/ID")
    auth(req)
    assert req.headers == {"x-amz-security-token": "helper-token"}
    for dest in (url + "../other", url + "%2e%2e/other", url.replace("shop", "shop2"),
                 url.replace("gateway", "evil")):
        req = SimpleNamespace(headers={}, url=dest)
        with pytest.raises(FdlError):
            auth(req)
        assert not req.headers
    for dest in ("http://remote/b/x/y", "file:///b/x/y", url + "?secret", url + "a/../../b"):
        with pytest.raises(FdlError):
            gateway.location(dest)
