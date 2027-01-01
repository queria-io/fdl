"""Release checks must still work with read-only and partial listing support."""

from __future__ import annotations

import json

from botocore.exceptions import ClientError
import pytest

from fdl import releases
from fdl.errors import FdlError
from fdl.store import Object, S3Store


def listing(count: int = 16) -> Object:
    entries = [
        {"fdl:version": f"1.0.{n}", "fdl:commit": str(n), "path": f"{n}.json"}
        for n in range(count)
    ]
    return Object(json.dumps({"resources": entries}).encode())


class History(S3Store):
    def __init__(self, count: int = 16):
        self.client = self
        self.bucket = "test"
        self.prefix = "nested"
        self.current = listing(count)
        self.heads: list[str] = []
        self.pages: list[str | None] = []
        self.records = [f"releases/1.0.{i}.json" for i in range(count)]

    def read(self, key):
        if key.startswith("releases/"):
            if key not in self.records:
                return None
            index = int(key.removesuffix(".json").split(".")[-1])
            return Object(json.dumps({
                "fdl:version": f"1.0.{index}", "fdl:commit": str(index), "path": f"{index}.json",
            }).encode())
        assert key == "datapackage.json"
        return self.current

    def exists(self, key):
        self.heads.append(key)
        return key in self.records

    def list_objects_v2(self, *, Bucket, Prefix, ContinuationToken=None):
        assert Bucket == self.bucket and Prefix == "nested/releases/"
        self.pages.append(ContinuationToken)
        start = int(ContinuationToken or 0)
        contents = [{"Key": self.full_key(k)} for k in self.records[start:start + 1000]]
        end = start + len(contents)
        return {
            "Prefix": Prefix,
            "KeyCount": len(contents),
            "Contents": contents,
            "IsTruncated": end < len(self.records),
            "NextContinuationToken": str(end) if end < len(self.records) else None,
        }


def test_list_requires_opt_in_and_an_expected_record(monkeypatch):
    monkeypatch.delenv("FDL_LIST_RELEASES", raising=False)
    store = History()
    assert releases.current(store) == store.current
    assert not store.pages and len(store.heads) == 35
    monkeypatch.setenv("FDL_LIST_RELEASES", "1")
    small = History(6)
    assert releases.current(small) == small.current
    assert small.pages == [None] and not small.heads
    empty = History(0)
    assert releases.current(empty) == empty.current
    assert not empty.pages and empty.heads
    tiny = History(1)
    tiny.records.append("releases/1.0.0.expired.json")
    with pytest.raises(FdlError, match="version list lost"):
        releases.current(tiny)
    assert tiny.pages == [None] and not tiny.heads
    assert releases.current(store) == store.current
    assert store.pages == [None] and len(store.heads) == 35


@pytest.mark.parametrize("suffix", ["1.0.0.expired", "1.0.4.withdrawn", "1.0.2000", "1.1.0", "2.0.0"])
def test_lost_history_on_last_page(monkeypatch, suffix):
    monkeypatch.setenv("FDL_LIST_RELEASES", "1")
    store = History(2000)
    store.records.append(f"releases/{suffix}.json")
    with pytest.raises(FdlError, match="version list lost"):
        releases.current(store)
    assert store.pages == [None, "1000", "2000"] and not store.heads


@pytest.mark.parametrize("failure", ["denied", "missing", "cycle", "partial", "conflict"])
def test_unusable_listing_probes_all_candidates(monkeypatch, failure):
    monkeypatch.setenv("FDL_LIST_RELEASES", "1")
    store = History()
    store.records.append("releases/1.0.0.expired.json")
    original = store.list_objects_v2

    def broken(**kwargs):
        if failure == "denied":
            raise ClientError({"Error": {"Code": "AccessDenied"}}, "ListObjectsV2")
        page = original(**kwargs)
        page["Contents"].pop()
        if failure != "partial":
            page["KeyCount"] -= 1
            page["IsTruncated"] = failure != "conflict"
            page["NextContinuationToken"] = None if failure == "missing" else "0"
        return page

    monkeypatch.setattr(store, "list_objects_v2", broken)
    with pytest.raises(FdlError, match="version list lost"):
        releases.current(store)
    assert len(store.heads) == 35


def test_concurrent_update_restarts_the_probe(monkeypatch):
    monkeypatch.setenv("FDL_LIST_RELEASES", "1")
    store = History()
    original = store.list_objects_v2

    def advance(**kwargs):
        if not store.pages:
            store.current = listing(17)
            store.records.append("releases/1.0.16.json")
        return original(**kwargs)

    monkeypatch.setattr(store, "list_objects_v2", advance)
    assert releases.current(store) == listing(17)
    assert store.pages == [None, None] and not store.heads


def test_incomplete_successful_listing_rechecks_individual_keys(monkeypatch):
    monkeypatch.setenv("FDL_LIST_RELEASES", "1")
    store = History()
    store.records.append("releases/1.0.0.withdrawn.json")
    monkeypatch.setattr(store, "listed_subset", lambda *_: set())
    with pytest.raises(FdlError, match="version list lost"):
        releases.current(store)
    assert len(store.heads) == 35


def test_reuse_individual_probes_requires_identical_list():
    store = History(1)
    previous = releases.current(store)
    store.heads.clear()
    store.current = Object(previous.bytes, "fresh-etag")
    assert releases.current(store, probed=previous).etag == "fresh-etag"
    assert not store.heads
    store.current = listing(2)
    store.records.append("releases/1.0.1.expired.json")
    with pytest.raises(FdlError, match="lost"):
        releases.current(store, probed=previous)


def test_listing_cannot_hide_a_reassigned_version(monkeypatch):
    monkeypatch.setenv("FDL_LIST_RELEASES", "1")
    store = History(1)
    read = store.read

    def replaced(key):
        if key == "releases/1.0.0.json":
            return Object(b'{"fdl:version":"1.0.0","fdl:commit":"other","path":"0.json"}')
        return read(key)

    monkeypatch.setattr(store, "read", replaced)
    with pytest.raises(FdlError, match="conflicts with releases"):
        releases.current(store)
    assert store.pages == [None]


def test_checked_records_do_not_replace_a_fresh_marker_listing(monkeypatch):
    monkeypatch.setenv("FDL_LIST_RELEASES", "1")
    store = History(2)
    reads = []
    read = store.read

    def capture(key):
        reads.append(key)
        return read(key)

    monkeypatch.setattr(store, "read", capture)
    previous = releases.current(store)
    reads.clear()
    assert releases.current(store, probed=previous) == previous
    assert reads == ["datapackage.json"]
    assert store.pages == [None, None]
    store.records.append("releases/1.0.1.expired.json")
    with pytest.raises(FdlError, match="lost"):
        releases.current(store, probed=previous)
