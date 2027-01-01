"""Replacement of catalog GETs requires explicit, full-object SHA-256 evidence."""

import base64
import hashlib
from pathlib import Path

from botocore.exceptions import ClientError
from moto import mock_aws
import pytest

from fdl import cli, host, local, push
from fdl.errors import FdlError
from fdl.project import Project
from fdl.store import CatalogWrites, S3Store


@pytest.fixture
def target(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FDL_AUTHOR_NAME", "Test")
    monkeypatch.delenv("FDL_VERIFY_CATALOG_PUT", raising=False)
    cli.main(["init", "--name", "demo"])
    project = Project(tmp_path)
    project.write_source({**project.source(), "licenses": ["CC0-1.0"]})
    Path("items.csv").write_text("id\n1\n")
    cli.main(["table", "add", "items.csv"])
    cli.main(["commit", "-m", "initial"])
    with mock_aws():
        store = S3Store("fdl-test", "ds", "us-east-1", access_key_id="test", secret_access_key="test")
        store.client.create_bucket(Bucket=store.bucket)
        yield project, host.Host("test", "https://example.org/demo/", store)


@pytest.mark.parametrize("mode", ["default", "verified", "absent", "unsupported", "composite"])
def test_push_still_parses_every_object(target, monkeypatch, mode):
    project, h = target
    cid = project.head()
    if mode != "default":
        monkeypatch.setenv("FDL_VERIFY_CATALOG_PUT", "1")
    put, read, scan = h.store.client.put_object, h.store.read, local._SnapshotReader.scan
    checks, gets, scans = [], [], []

    def record_read(key):
        if key.startswith(("catalog/", "rest/")):
            gets.append(key)
        return read(key)

    def record_scan(reader, *args):
        scans.append(reader)
        return scan(reader, *args)

    def record_put(**args):
        digest = args.get("ChecksumSHA256") if "ChecksumAlgorithm" in args else None
        if digest is not None:
            key = args["Key"]
            assert key.startswith((f"ds/catalog/{cid}/", f"ds/rest/{cid}/"))
            assert args["IfNoneMatch"] == "*"
            assert args["ContentLength"] == len(args["Body"])
            assert base64.b64encode(hashlib.sha256(args["Body"]).digest()).decode() == digest
            checks.append(key)
            if mode == "unsupported":
                raise ClientError({"Error": {"Code": "NotImplemented"}}, "PutObject")
        result = put(**args)
        if digest is not None:
            if mode == "absent":
                result.pop("ChecksumSHA256", None)
            elif mode == "composite":
                result["ChecksumType"] = "COMPOSITE"
                result["ChecksumSHA256"] = digest + "-1"
            else:
                result["ChecksumSHA256"] = digest
        return result

    monkeypatch.setattr(h.store.client, "put_object", record_put)
    monkeypatch.setattr(h.store, "read", record_read)
    monkeypatch.setattr(local._SnapshotReader, "scan", record_scan)
    push.push(project, h, cid)
    assert len(scans) == 2  # Frozen local commit once, then the uploaded snapshot.
    assert len(checks) == {"default": 0, "unsupported": 1}.get(mode, 4)
    assert len(gets) == (0 if mode == "verified" else 4)
    for name in ("data.avro", "snap-1.avro"):
        key = f"ds/catalog/{cid}/main.items/metadata/{name}"
        assert h.store.client.head_object(Bucket=h.store.bucket, Key=key)["ContentType"] == "application/octet-stream"


def test_mismatch_prevents_descriptor_creation(target, monkeypatch):
    project, h = target
    cid = project.head()
    monkeypatch.setenv("FDL_VERIFY_CATALOG_PUT", "1")
    put = h.store.client.put_object

    def wrong_checksum(**args):
        result = put(**args)
        if "ChecksumSHA256" in args:
            result["ChecksumSHA256"] = "wrong"
        return result

    monkeypatch.setattr(h.store.client, "put_object", wrong_checksum)
    with pytest.raises(FdlError, match="SHA-256 mismatch"):
        push.push(project, h, cid)
    assert h.store.read(f"datapackage-{cid}.json") is None


def test_existing_object_is_read_back(target, monkeypatch):
    project, h = target
    cid = project.head()
    key = f"catalog/{cid}/main.items/metadata/data.avro"
    monkeypatch.setenv("FDL_VERIFY_CATALOG_PUT", "1")
    push.push(project, h, cid)
    h.store.delete(f"datapackage-{cid}.json")
    data = h.store.read(key).bytes
    h.store.client.put_object(Bucket=h.store.bucket, Key=h.store.full_key(key), Body=bytes(len(data)))
    with pytest.raises(FdlError, match="Avro|avro"):
        push.push(project, h, cid)
    assert h.store.read(f"datapackage-{cid}.json") is None


def test_cache_budget_keeps_later_objects_on_readback_path(target):
    _, h = target
    writes = CatalogWrites(h.store)
    writes._remaining = 1
    assert writes.create("catalog/test/file", b"ab", binary=True)
    assert not writes.confirmed
    assert h.store.read("catalog/test/file").bytes == b"ab"


@pytest.mark.parametrize("mode", ["verified", "missing", "wrong"])
def test_shared_leaf_needs_its_own_receipt(target, monkeypatch, mode):
    from fdl import publish

    project, h = target
    cid = project.head()
    monkeypatch.setenv("FDL_VERIFY_CATALOG_PUT", "1")
    monkeypatch.setenv("FDL_SHARE_ICEBERG", "1")
    leaf = f"rest/{cid}/v1/namespaces/main/tables/items"
    put, read = h.store.client.put_object, h.store.read
    reads = []

    def checksum(**args):
        result = put(**args)
        if args["Key"] == "ds/" + leaf:
            assert "ChecksumSHA256" in args
            if mode == "missing":
                result.pop("ChecksumSHA256", None)
            else:
                result["ChecksumSHA256"] = args["ChecksumSHA256"] if mode == "verified" else "wrong"
        return result

    def capture(key):
        reads.append(key)
        return read(key)

    monkeypatch.setattr(h.store.client, "put_object", checksum)
    monkeypatch.setattr(h.store, "read", capture)
    if mode == "wrong":
        with pytest.raises(FdlError, match="SHA-256 mismatch"):
            publish.publish(project, h, cid, on_push=lambda: None)
        assert read("datapackage.json") is None
        return
    publish.publish(project, h, cid, on_push=lambda: None)
    assert reads.count(leaf) == int(mode == "missing")
    reads.clear()
    publish.publish(project, h, cid)
    assert leaf in reads


@pytest.mark.parametrize("mode", ["verified", "missing", "retry"])
def test_combined_rest_listing_receipt_is_scoped_to_one_attempt(target, monkeypatch, mode):
    from fdl import publish, versions

    project, h = target
    cid = project.head()
    monkeypatch.setenv("FDL_VERIFY_CATALOG_PUT", "1")
    monkeypatch.delenv("FDL_LIST_CATALOG", raising=False)
    key = f"rest/{cid}/v1/namespaces/main/tables"
    put, matches = h.store.client.put_object, h.store.matches
    probes = []

    def checksum(**args):
        result = put(**args)
        if args["Key"] == "ds/" + key:
            if mode == "missing":
                result.pop("ChecksumSHA256", None)
            else:
                result["ChecksumSHA256"] = args["ChecksumSHA256"]
        return result

    def probe(path, *args):
        probes.append(path)
        return matches(path, *args)

    def conflict(*args):
        h.store.delete(key)
        return False

    monkeypatch.setattr(h.store.client, "put_object", checksum)
    monkeypatch.setattr(h.store, "matches", probe)
    if mode == "retry":
        monkeypatch.setattr(versions, "write_list", conflict)
        # The immutable record precedes the failed index write. The retry
        # probes the listing again but reports the unindexed release first.
        with pytest.raises(FdlError, match="unindexed release"):
            publish.publish(project, h, cid, on_push=lambda: None)
        assert h.store.read("datapackage.json") is None
    else:
        publish.publish(project, h, cid, on_push=lambda: None)
    assert probes.count(key) == int(mode != "verified")
