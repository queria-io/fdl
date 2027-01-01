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

    def _put(self, key: str, data: bytes) -> Object:
        self.objects[key] = Object(data, str(uuid.uuid4()))
        return self.objects[key]

    def _create_raw(self, key: str, data: bytes) -> Object | None:
        return None if key in self.objects else self._put(key, data)

    def _replace_raw(self, key: str, data: bytes, etag: str | None) -> Object | None:
        return self._put(key, data) if self.objects[key].etag == etag else None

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


def test_a_connection_dropped_in_the_body_is_retried(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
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
        assert s3.stream_hash("a", 10, tmp_path) == f"sha256:{hashlib.sha256(b'0123456789').hexdigest()}"
        assert (tmp_path / "a").read_bytes() == b"0123456789"
    finally:
        server.shutdown()
        server.server_close()
    assert len(calls) == 4


def test_commit_scan_mirror(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from io import BytesIO
    from fdl.commit import _add_hashes
    from fdl.host import Host
    from fdl.manifest import DataFile, StoredFile
    from fdl.profile import Sources
    from fdl.project import Project
    from fdl.store import LocalStore

    s3 = _s3()
    host = Host("test", "https://example.org/", s3)
    project = Project(tmp_path)
    source = Sources(project, store=s3)
    source.mirror = tmp_path / "scratch"
    source.mirror.mkdir()
    payload = b"z" * (2**20 + 1)
    calls = []

    def get(**kwargs: Any) -> dict[str, Any]:
        assert kwargs["IfMatch"] == '"fixed"'
        assert "Range" not in kwargs
        calls.append(kwargs["Key"])
        return {"Body": BytesIO(payload)}

    monkeypatch.setattr(s3.client, "get_object", get)
    monkeypatch.setattr(s3.client, "head_object", lambda **kw: {
        "ETag": '"fixed"', "ContentLength": len(payload)
    })
    with pytest.raises(FdlError, match="another size"):
        s3.stream_hash("bad", 1, source.mirror)
    with pytest.raises(FdlError, match="invalid relative"):
        s3.stream_hash("../bad", len(payload), source.mirror)
    assert calls == []
    data = DataFile(StoredFile("lake/data", len(payload)))
    data.deletes = DataFile(StoredFile("lake/delete", len(payload)))
    assert _add_hashes(project, {"t": [data]}, None, host, source) == 0
    assert isinstance(source._store, LocalStore)
    assert len(calls) == 2
    for item in (data, data.deletes):
        assert item.file.hash == "sha256:" + hashlib.sha256(payload).hexdigest()
        assert (source.mirror / item.file.path).read_bytes() == payload

    partial = Sources(project, store=s3)
    partial.mirror = source.mirror
    data.deletes.file.hash = None
    assert _add_hashes(project, {"t": [data]}, None, host, partial) == 0
    assert partial._store is s3


def test_commit_cleans_scan_directory_on_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fdl import commit, ducklake
    from fdl.host import Host
    from fdl.project import Project

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setenv("FDL_SCAN_TEMP_DIR", str(scratch))
    monkeypatch.setattr(ducklake, "catalog", lambda project: ducklake.Catalog(tmp_path / "db", tmp_path))

    def fail(*args: Any) -> None:
        directory = args[-1].mirror
        assert directory.parent == scratch.resolve()
        (directory / "data").write_bytes(b"temporary")
        raise RuntimeError("interrupted")

    monkeypatch.setattr(commit, "_draft", fail)
    with pytest.raises(RuntimeError, match="interrupted"):
        commit.commit(Project(tmp_path), None, None, Host("test", "https://example.org/", _s3()), None, None)
    assert not list(scratch.iterdir())


def test_released_writer_uses_observed_etag_without_creating_again(monkeypatch):
    bucket = _Bucket()
    writer = store_mod._make_writer()
    assert bucket._claim(writer)
    bucket._release(writer["owner"])
    released = bucket.objects[WRITER]

    def no_create(*args):
        raise AssertionError("a released lock already exists")

    monkeypatch.setattr(bucket, "_create_raw", no_create)
    assert bucket._claim(store_mod._make_writer())
    owner = bucket.objects[WRITER]
    # Another writer claimed this lock after the GET. Conditional replace
    # must still fail even if we see the old unlocked object.
    monkeypatch.setattr(bucket, "read", lambda key: released)
    assert not bucket._claim(store_mod._make_writer())
    assert bucket.objects[WRITER] == owner


def test_forbidden_missing_lock_uses_conditional_create(monkeypatch):
    from botocore.exceptions import ClientError
    bucket = _Bucket()

    def forbidden(key):
        raise ClientError({"ResponseMetadata": {"HTTPStatusCode": 403}}, "GetObject")

    monkeypatch.setattr(bucket, "read", forbidden)
    assert bucket._claim(store_mod._make_writer())
    assert not bucket._claim(store_mod._make_writer())


@pytest.mark.parametrize("with_tag", [True, False])
def test_release_uses_claim_etag_or_reads_current_owner(monkeypatch, with_tag):
    s3 = _s3()
    lock = None
    reads = 0

    def read(key):
        nonlocal reads
        assert key == WRITER
        reads += 1
        return lock

    def put_object(*, Body, **args):
        nonlocal lock
        if lock is None:
            assert args["IfNoneMatch"] == "*"
        else:
            assert args["IfMatch"] == lock.etag
        lock = Object(Body, str(uuid.uuid4()))
        return {"ETag": lock.etag} if with_tag else {}

    def fail():
        raise RuntimeError("boom")

    monkeypatch.setattr(s3, "read", read)
    monkeypatch.setattr(s3.client, "put_object", put_object)

    for attempt in (1, 2):
        with pytest.raises(RuntimeError, match="boom"):
            s3.exclusive(fail)
        assert reads == attempt * (1 if with_tag else 2)
        assert json.loads(lock.bytes)["owner"] is None


def test_release_after_heartbeat_uses_fresh_etag(monkeypatch):
    bucket = _Bucket()
    beat = threading.Event()
    original = bucket._heartbeat

    def heartbeat(writer):
        original(writer)
        beat.set()

    monkeypatch.setattr(store_mod, "HEARTBEAT", 0.02)
    monkeypatch.setattr(bucket, "_heartbeat", heartbeat)
    assert bucket.exclusive(lambda: beat.wait(5))
    assert json.loads(bucket.objects[WRITER].bytes)["owner"] is None


def test_release_does_not_overwrite_a_replaced_lock():
    bucket = _Bucket()
    other = b'{"owner":"another"}'
    with pytest.raises(FdlError, match="writer lock changed"):
        bucket.exclusive(lambda: bucket._put(WRITER, other))
    assert bucket.objects[WRITER].bytes == other
