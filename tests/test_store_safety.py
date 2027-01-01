"""Writes stop with the lock, deletions report failures, and uploads are plain PUTs."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.server
import json
from pathlib import Path
import threading
import time
from typing import Any
import uuid

import pytest
from botocore.awsrequest import AWSResponse

from fdl import store as store_mod
from fdl.errors import FdlError
from fdl.store import WRITER, Object, S3Store


def _s3(retries: int = 0) -> S3Store:
    return S3Store(
        "bucket",
        "prefix",
        "auto",
        endpoint="https://example.invalid",
        access_key_id="id",
        secret_access_key="secret",
        retries=retries,
    )


class _Bucket(S3Store):
    """The real lock over objects in memory, with slow deletions."""

    def __init__(self) -> None:
        super().__init__(
            "b", "p", "auto", access_key_id="id", secret_access_key="secret", retries=0
        )
        self.objects: dict[str, Object] = {}
        self.started: list[float] = []
        self.running = threading.Event()

    def read(self, key: str) -> Object | None:
        return self.objects.get(key)

    def _put(self, key: str, data: bytes) -> bool:
        self.objects[key] = Object(data, str(uuid.uuid4()))
        return True

    def _create_raw(self, key: str, data: bytes) -> bool:
        return key not in self.objects and self._put(key, data)

    def _replace_raw(self, key: str, data: bytes, etag: str | None) -> bool:
        return self.objects[key].etag == etag and self._put(key, data)

    def delete(self, key: str) -> None:
        with self.writing():
            self.started.append(time.monotonic())
            self.running.set()
            time.sleep(0.02)


def test_losing_the_lock_stops_writes_in_worker_threads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store_mod, "HEARTBEAT", 0.05)
    bucket = _Bucket()
    keys = [f"tables/{i}.parquet" for i in range(2000)]

    def steal() -> None:
        bucket.running.wait(5)
        bucket._put(WRITER, json.dumps({"owner": "another"}).encode())

    def work() -> None:
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(bucket.delete, keys))

    thief = threading.Thread(target=steal)
    thief.start()
    with pytest.raises(FdlError, match="writer lock changed"):
        bucket.exclusive(work)
    thief.join()
    assert 0 < len(bucket.started) < len(keys) / 2
    assert json.loads(bucket.objects[WRITER].bytes) == {"owner": "another"}


class _Deletes:
    def __init__(self, *errors: list[dict[str, str]]) -> None:
        self.errors = list(errors)
        self.asked: list[list[str]] = []

    def list_objects_v2(self, **_: Any) -> dict[str, Any]:
        return {"Contents": [{"Key": "prefix/catalog/x/a"}, {"Key": "prefix/catalog/x/b"}]}

    def delete_objects(self, *, Delete: dict[str, Any], **_: Any) -> dict[str, Any]:
        self.asked.append([o["Key"] for o in Delete["Objects"]])
        return {"Errors": self.errors.pop(0)} if self.errors else {}


def test_a_refused_deletion_is_an_error() -> None:
    s3 = _s3()
    s3.client = _Deletes([{"Key": "prefix/catalog/x/a", "Code": "AccessDenied"}])
    with pytest.raises(FdlError, match="1 objects were not deleted: AccessDenied"):
        s3.delete_dir("catalog/x/")


def test_a_deletion_that_failed_for_now_is_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store_mod.time, "sleep", lambda _: None)
    s3 = _s3(retries=2)
    s3.client = _Deletes([{"Key": "prefix/catalog/x/b", "Code": "SlowDown"}])
    s3.delete_dir("catalog/x/")
    assert s3.client.asked == [["prefix/catalog/x/a", "prefix/catalog/x/b"], ["prefix/catalog/x/b"]]


def test_single_get_pairs_etag_with_retried_body(monkeypatch: pytest.MonkeyPatch) -> None:
    from io import BytesIO

    from botocore.exceptions import IncompleteReadError

    class Partial(BytesIO):
        def read(self):
            raise IncompleteReadError(actual_bytes=1, expected_bytes=2)

    class Client:
        def __init__(self):
            self.calls = 0
            self.bodies = [Partial(), BytesIO(b"new"), BytesIO(b"unknown")]

        def get_object(self, *, Bucket, Key):
            assert (Bucket, Key) == ("bucket", "prefix/a")
            self.calls += 1
            return {
                "ETag": ['"old"', '"new"', None][self.calls - 1],
                "Body": self.bodies[self.calls - 1],
            }

    monkeypatch.setattr(store_mod.time, "sleep", lambda _: None)
    s3 = _s3(retries=1)
    client = Client()
    s3.client = client
    assert s3.read("a") == Object(b"new", '"new"')
    assert client.calls == 2
    with pytest.raises(FdlError, match="no ETag"):
        s3.read("a")
    assert all(body.closed for body in client.bodies)


def test_uploads_are_plain_puts(tmp_path: Path) -> None:
    s3 = _s3()
    sent: list[dict[str, str]] = []

    class _Raw:
        def stream(self, *_: Any, **__: Any) -> Any:
            return iter([b""])

    def answer(request: Any, **_: Any) -> AWSResponse:
        sent.append({k.lower(): str(v) for k, v in request.headers.items()})
        return AWSResponse(request.url, 200, {"ETag": '"x"'}, _Raw())

    s3.client.meta.events.register("before-send.s3", answer)
    data = tmp_path / "a.parquet"
    data.write_bytes(b"a" * 100)
    s3.upload("tables/a.parquet", data)
    s3.create("datapackage.json", b"{}")
    assert [h["content-length"] for h in sent] == ["100", "2"]
    for headers in sent:
        assert not {"expect", "transfer-encoding", "content-encoding", "x-amz-trailer"} & set(headers)


def test_a_connection_dropped_in_the_body_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store_mod.time, "sleep", lambda _: None)
    calls: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_HEAD(self) -> None:
            self._headers()

        def do_GET(self) -> None:
            calls.append(self.path)
            self._headers()
            # The first response stops halfway through the object.
            self.wfile.write(b"0123456789" if len(calls) % 2 == 0 else b"01234")
            self.close_connection = True

        def _headers(self) -> None:
            self.send_response(200)
            self.send_header("ETag", '"e"')
            self.send_header("Content-Length", "10")
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        s3 = S3Store(
            "bucket",
            "prefix",
            "auto",
            endpoint=f"http://127.0.0.1:{server.server_port}",
            access_key_id="id",
            secret_access_key="secret",
            retries=1,
        )
        obj = s3.read("a")
        assert obj is not None and obj.bytes == b"0123456789"
        assert s3.hash("a") == f"sha256:{hashlib.sha256(b'0123456789').hexdigest()}"
    finally:
        server.shutdown()
        server.server_close()
    assert len(calls) == 4
