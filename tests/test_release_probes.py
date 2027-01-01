"""Release checks must still work with read-only and partial listing support."""

from __future__ import annotations

import json

from botocore.exceptions import ClientError
import pytest

from fdl import releases
from fdl.errors import FdlError
from fdl.store import Object, S3Store


def entry(n):
    commit = f"019a3c4e-7b2a-7000-8000-{n:012x}"
    return {
        "name": f"1.0.{n}", "fdl:commit": commit, "path": f"datapackage-{commit}.json",
        "hash": "sha256:" + "a" * 64,
    }


def listing(count: int = 16) -> Object:
    return Object(json.dumps({
        "resources": [entry(n) for n in range(count)],
        "name": "test", "id": "019a3c4e-7b2a-7000-8000-000000000001",
    }).encode())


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
            if key.endswith(".expired.json"):
                return Object(b'{"fdl:expired":"2026-12-01T00:00:00Z"}')
            index = int(key.removesuffix(".json").split(".")[-1])
            record = entry(index)
            if index:
                record["previous"] = f"1.0.{index - 1}"
            return Object(json.dumps(record).encode())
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
    assert not store.pages and len(store.heads) == 19
    monkeypatch.setenv("FDL_LIST_RELEASES", "1")
    small = History(6)
    assert releases.current(small) == small.current
    assert small.pages == [None] and not small.heads
    empty = History(0)
    assert releases.current(empty) == empty.current
    assert not empty.pages and empty.heads
    tiny = History(1)
    tiny.records.append("releases/1.0.0.expired.json")
    with pytest.raises(FdlError, match="conflicts with|unindexed release"):
        releases.current(tiny)
    assert tiny.pages == [None] and not tiny.heads
    assert releases.current(store) == store.current
    assert store.pages == [None] and len(store.heads) == 19


@pytest.mark.parametrize("suffix", ["1.0.0.expired", "1.0.2000", "1.1.0", "2.0.0"])
def test_lost_history_on_last_page(monkeypatch, suffix):
    monkeypatch.setenv("FDL_LIST_RELEASES", "1")
    store = History(2000)
    store.records.append(f"releases/{suffix}.json")
    with pytest.raises(FdlError, match="conflicts with|unindexed release"):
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
    with pytest.raises(FdlError, match="conflicts with|unindexed release"):
        releases.current(store)
    assert "releases/1.0.0.expired.json" in store.heads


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
    store.records.append("releases/1.0.0.expired.json")
    monkeypatch.setattr(store, "listed_subset", lambda *_: set())
    with pytest.raises(FdlError, match="conflicts with|unindexed release"):
        releases.current(store)
    assert "releases/1.0.0.expired.json" in store.heads


def test_reuse_individual_probes_requires_identical_list():
    store = History(1)
    previous = releases.current(store)
    store.heads.clear()
    store.current = Object(previous.bytes, "fresh-etag")
    assert releases.current(store, probed=previous).etag == "fresh-etag"
    assert not store.heads
    store.current = listing(2)
    store.records.append("releases/1.0.1.expired.json")
    with pytest.raises(FdlError, match="conflicts with|missing releases"):
        releases.current(store, probed=previous)


def test_listing_cannot_hide_a_reassigned_version(monkeypatch):
    monkeypatch.setenv("FDL_LIST_RELEASES", "1")
    store = History(1)
    read = store.read

    def replaced(key):
        if key == "releases/1.0.0.json":
            return Object(json.dumps(entry(0) | {"fdl:commit": "other"}).encode())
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
    with pytest.raises(FdlError, match="conflicts with|missing releases"):
        releases.current(store, probed=previous)


@pytest.fixture
def cached(tmp_path, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("FDL_LIST_RELEASES", "1")
    monkeypatch.setenv("FDL_CACHE_RELEASES", "1")
    store = History(3)
    store.project_root = tmp_path
    store.region = "test"
    store.meta = SimpleNamespace(endpoint_url="https://example.org")
    reads = []
    read, listing_page = store.read, store.list_objects_v2

    def tagged(key):
        obj = read(key)
        if key.startswith("releases/") and obj:
            reads.append(key)
            return Object(obj.bytes, '"tag"')
        return obj

    def page(**kwargs):
        result = listing_page(**kwargs)
        for item in result["Contents"]:
            obj = read(item["Key"].removeprefix("nested/"))
            item.update(ETag='"tag"', Size=len(obj.bytes))
        return result

    monkeypatch.setattr(store, "read", tagged)
    monkeypatch.setattr(store, "list_objects_v2", page)
    releases.current(store)
    assert sorted(reads) == store.records
    reads.clear()
    return store, reads


def test_cache_requires_current_validators_and_same_destination(cached):
    store, reads = cached
    releases.current(store)
    assert not reads and store.pages == [None, None]
    store.meta.endpoint_url = "https://other.example.org"
    releases.current(store)
    assert sorted(reads) == store.records


@pytest.mark.parametrize("reason", ["disabled", "no_list", "retry", "corrupt", "denied", "partial"])
def test_cache_full_fallback(cached, monkeypatch, reason):
    store, reads = cached
    if reason == "disabled":
        monkeypatch.delenv("FDL_CACHE_RELEASES")
    elif reason == "no_list":
        monkeypatch.delenv("FDL_LIST_RELEASES")
    elif reason == "corrupt":
        (store.project_root / ".fdl/release-checks-v1.json").write_bytes(b"{")
    elif reason in ("denied", "partial"):
        def unavailable(*args, validators):
            validators.update({key: ('"tag"', 50) for key in store.records})
            return None if reason == "denied" else set(store.records[:-1])
        monkeypatch.setattr(store, "listed_subset", unavailable)
    releases.current(store, retrying=reason == "retry")
    assert sorted(reads) == store.records


@pytest.mark.parametrize("field,value", [("Size", 1), ("ETag", '"new"'), ("ETag", None), ("ETag", 'W/"tag"')])
def test_changed_validator_fetches_only_one_body(cached, monkeypatch, field, value):
    store, reads = cached
    page = store.list_objects_v2

    def changed(**kwargs):
        response = page(**kwargs)
        response["Contents"][1][field] = value
        return response

    monkeypatch.setattr(store, "list_objects_v2", changed)
    releases.current(store)
    assert reads == [store.records[1]]


def test_cached_record_cannot_authorize_reassignment_or_expiration(cached):
    store, reads = cached
    data = json.loads(store.current.bytes)
    releases.check_records(store, releases.Listed.read(data), data)
    assert sorted(reads) == store.records
    reads.clear()
    data["resources"][0] = entry(42) | {"name": "1.0.0"}
    store.current = Object(json.dumps(data).encode())
    with pytest.raises(FdlError, match="conflicts with"):
        releases.current(store)
    assert reads == [store.records[0]]


def test_cache_wont_learn_a_racing_get_or_skip_new_records(cached, monkeypatch):
    store, reads = cached
    read = store.read
    store.current = listing(4)
    store.records.append("releases/1.0.3.json")

    def raced(key):
        obj = read(key)
        if key == store.records[-1]:
            return Object(obj.bytes, '"other"')
        return obj

    monkeypatch.setattr(store, "read", raced)
    for _ in range(2):
        releases.current(store)
    assert reads == [store.records[-1]] * 2


def test_failed_validation_never_commits_partial_cache(cached, monkeypatch):
    store, _ = cached
    path = store.project_root / ".fdl/release-checks-v1.json"
    before = path.read_bytes()
    store.current = listing(4)
    store.records.append("releases/1.0.3.json")
    read = store.read

    def invalid(key):
        if key == store.records[-1]:
            return Object(b'{"previous":"1.0.2"}', '"tag"')
        return read(key)

    monkeypatch.setattr(store, "read", invalid)
    with pytest.raises(FdlError, match="invalid release record"):
        releases.current(store)
    assert path.read_bytes() == before


def test_cache_requires_complete_pagination(cached, monkeypatch):
    store, reads = cached
    store.current = listing(1001)
    store.records = [f"releases/1.0.{i}.json" for i in range(1001)]
    releases.current(store)
    assert len(reads) == 998
    assert store.pages[-2:] == [None, "1000"]
    reads.clear()
    releases.current(store)
    assert not reads
    page = store.list_objects_v2

    def broken(**kwargs):
        result = page(**kwargs)
        if "ContinuationToken" in kwargs:
            result["KeyCount"] += 1
        return result

    monkeypatch.setattr(store, "list_objects_v2", broken)
    releases.current(store)
    assert sorted(reads) == sorted(store.records)


def test_cached_successor_cannot_cover_a_gap(cached):
    store, reads = cached
    data = json.loads(store.current.bytes)
    data["resources"].pop(1)
    store.current = Object(json.dumps(data).encode())
    with pytest.raises(FdlError, match="inconsistent predecessor"):
        releases.current(store)
    assert reads == [store.records[2]]


def test_cache_binds_the_whole_public_entry(cached):
    store, reads = cached
    data = json.loads(store.current.bytes)
    data["resources"][1]["fdl:published"] = "2026-12-01T00:00:00Z"
    store.current = Object(json.dumps(data).encode())
    with pytest.raises(FdlError, match="conflicts with"):
        releases.current(store)
    assert reads == [store.records[1]]


def test_cached_expiration_rechecks_marker_and_checkpoint(cached, monkeypatch):
    store, reads = cached
    data = json.loads(store.current.bytes)
    old = data["resources"][0]
    del old["hash"]
    old["fdl:expired"] = "2026-12-01T00:00:00Z"
    store.current = Object(json.dumps(data).encode())
    marker = "releases/1.0.0.expired.json"
    store.records.append(marker)
    checkpoint = f"expiration/{old['fdl:commit']}.json"
    exists = store.exists
    monkeypatch.setattr(store, "exists", lambda key: key == checkpoint or exists(key))
    releases.current(store)
    assert reads == [store.records[0], marker]
    reads.clear()
    releases.current(store)
    assert not reads

    page = store.list_objects_v2

    def changed(**kwargs):
        result = page(**kwargs)
        result["Contents"][-1]["ETag"] = '"new"'
        return result

    with monkeypatch.context() as patch:
        patch.setattr(store, "list_objects_v2", changed)
        releases.current(store)
        assert reads == [store.records[0], marker]
    releases.current(store)
    reads.clear()
    monkeypatch.setattr(store, "exists", exists)
    with pytest.raises(FdlError, match="missing expiration checkpoint"):
        releases.current(store)
    assert not reads
