"""Request budgets and recovery for unpublished catalogs."""

from pathlib import Path
from threading import Barrier

import pytest

from fdl import cli, rest
from fdl.errors import FdlError
from fdl.project import Project
from fdl.store import LocalStore, Store


def test_push_probes_and_repairs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "project"
    site = tmp_path / "site"
    root.mkdir()
    site.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("FDL_AUTHOR_NAME", "Test")
    cli.main(["init", "--name", "demo"])
    cli.main(["host", "add", str(site), "--url", "https://example.org/demo/"])
    project = Project(root)
    project.write_source({**project.source(), "licenses": ["CC0-1.0"]})
    (root / "items.csv").write_text("id\n1\n")
    cli.main(["table", "add", "items.csv"])
    cli.main(["publish", "-m", "initial"])
    parent = project.head()
    (root / "items.fdl.yml").write_text("table: main.items\ndescription: Items\n")
    cli.main(["commit", "-m", "describe"])
    current = project.head()
    assert current and current != parent

    reads = []
    probes = []
    read = LocalStore.read
    matches = LocalStore.matches

    def counted_read(self, key):
        if self.root == site:
            reads.append(key)
        return read(self, key)

    def counted_matches(self, key, *args):
        if self.root == site and key.startswith(("catalog/", "rest/")):
            probes.append(key)
        return matches(self, key, *args)

    monkeypatch.setattr(LocalStore, "read", counted_read)
    monkeypatch.setattr(LocalStore, "matches", counted_matches)
    cli.main(["push", current])
    assert reads.count("datapackage.json") == 1
    assert reads.count(f"datapackage-{parent}.json") == 1
    assert len(probes) == 2

    # Simulate interruption before writing the commit descriptor. Both
    # completion files exist, but an earlier object in each tree is missing.
    (site / f"datapackage-{current}.json").unlink()
    listing = site / f"rest/{current}/v1/namespaces/main/tables/items"
    data = site / f"catalog/{current}/main.items/metadata/data.avro"
    listing.unlink()
    data.unlink()
    cli.main(["push", current])
    assert listing.is_file() and data.is_file()

    # An explicit ID still checks history inside the publication lock.
    unlisted_mark = site / "releases/1.0.0.expired.json"
    unlisted_mark.write_text("{}")
    before = (site / "datapackage.json").read_bytes()
    with pytest.raises(SystemExit):
        cli.main(["publish", current])
    assert (site / "datapackage.json").read_bytes() == before
    unlisted_mark.unlink()
    reads.clear()
    cli.main(["publish", current])
    assert reads.count(f"datapackage-{current}.json") == 1
    # One immutable record per existing release protects against reassignment.
    assert [key for key in reads if key.startswith("releases/")] == ["releases/1.0.0.json"]
    reads.clear()
    cli.main(["publish", "-m", "unchanged"])
    assert reads.count("datapackage.json") == 1


def test_parallel_rest_conflict_stops_before_listings() -> None:
    leaves = Barrier(2)
    written = []

    class Remote(Store):
        is_s3 = True

        def create(self, key, data):
            written.append(key)
            leaves.wait(timeout=5)
            return False

        def read(self, key):
            return None

    catalog = rest.Catalog()
    catalog.add("main.more", "https://example.org/metadata", {})
    catalog.add("main.items", "https://example.org/metadata", {})
    with pytest.raises(FdlError, match="missing .* after conditional write"):
        catalog.write(Remote(), "id")
    assert len(written) == 2
    assert all(key.endswith(("/tables/items", "/tables/more")) for key in written)


def test_s3_publish_resumes_partial_conditional_creates_under_one_lock(tmp_path, monkeypatch):
    from moto import mock_aws
    from fdl import host, publish, push
    from fdl.store import S3Store

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FDL_AUTHOR_NAME", "Test")
    cli.main(["init", "--name", "demo"])
    project = Project(tmp_path)
    project.write_source({**project.source(), "licenses": ["CC0-1.0"]})
    (tmp_path / "items.csv").write_text("id\n1\n")
    cli.main(["table", "add", "items.csv"])
    cli.main(["commit", "-m", "initial"])
    cid = project.head()
    with mock_aws():
        store = S3Store("fdl-test", "ds", "us-east-1", access_key_id="test", secret_access_key="test")
        store.client.create_bucket(Bucket="fdl-test")
        target = host.Host("test", "https://example.org/demo/", store)
        matches, create, exclusive = store.matches, store.create, store.exclusive
        probes, locks = [], []

        def probe(key, *args):
            probes.append(key)
            return matches(key, *args)

        def lock(work):
            locks.append(True)
            return exclusive(work)

        def interrupt(key, data):
            if key == f"datapackage-{cid}.json":
                raise FdlError("interrupted")
            return create(key, data)

        monkeypatch.setattr(store, "matches", probe)
        monkeypatch.setattr(store, "exclusive", lock)
        monkeypatch.setattr(store, "create", interrupt)
        with pytest.raises(FdlError, match="interrupted"):
            push.push(project, target, cid)
        assert not any(key.startswith(("catalog/", "rest/")) for key in probes)
        data = f"catalog/{cid}/main.items/metadata/data.avro"
        meta = f"catalog/{cid}/main.items/metadata/v1.metadata.json"
        previous = store.read(meta).bytes
        store.delete(data)
        store.delete(f"rest/{cid}/v1/namespaces/main/tables/items")
        locks.clear()
        monkeypatch.setattr(store, "create", create)
        assert str(publish.publish(project, target, cid, on_push=lambda: None)) == "1.0.0"
        assert len(locks) == 1
        assert store.read(meta).bytes == previous
        assert store.read(data) is not None
        assert data not in probes
        assert not any(k.startswith("rest/v1/") for k in probes)
        store.delete(data)
        with pytest.raises(FdlError, match="missing Iceberg metadata .*data.avro"):
            publish.publish(project, target, cid)


def test_catalog_listing_requires_opt_in_and_falls_back_by_prefix(tmp_path, monkeypatch):
    from moto import mock_aws
    from fdl import host, publish, push
    from fdl.store import S3Store

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FDL_AUTHOR_NAME", "Test")
    monkeypatch.delenv("FDL_LIST_CATALOG", raising=False)
    monkeypatch.setenv("FDL_LIST_RELEASES", "1")
    cli.main(["init", "--name", "demo"])
    project = Project(tmp_path)
    project.write_source({**project.source(), "licenses": ["CC0-1.0"]})
    (tmp_path / "items.csv").write_text("id\n1\n")
    cli.main(["table", "add", "items.csv"])
    cli.main(["commit", "-m", "initial"])
    cid = project.head()
    snap = project.commit_manifest(cid)
    with mock_aws():
        store = S3Store("fdl-test", "ds", "us-east-1", access_key_id="test", secret_access_key="test")
        store.client.create_bucket(Bucket="fdl-test")
        target = host.Host("test", "https://example.org/demo/", store)
        lists, heads = [], []
        listing, matches = store.listed_subset, store.matches

        def listed(prefix, keys):
            lists.append(prefix)
            return listing(prefix, keys)

        def match(key, *args):
            heads.append(key)
            return matches(key, *args)

        monkeypatch.setattr(store, "listed_subset", listed)
        monkeypatch.setattr(store, "matches", match)
        push.push(project, target, cid)
        assert not push.missing(target, cid, snap)
        assert not lists
        heads.clear()
        monkeypatch.setenv("FDL_LIST_CATALOG", "1")
        assert not push.missing(target, cid, snap)
        assert sorted(lists) == [f"catalog/{cid}/", f"rest/{cid}/v1/"]
        assert not any(k.startswith(("catalog/", "rest/")) for k in heads)
        assert any(k.startswith("tables/") for k in heads)

        # A partial listing must trigger HEAD checks even for the returned keys.
        heads.clear()
        key = f"catalog/{cid}/main.items/metadata/data.avro"
        monkeypatch.setattr(store, "listed_subset", lambda prefix, keys: keys - {key})
        assert not push.missing(target, cid, snap)
        assert len([k for k in heads if k.startswith("catalog/")]) == 3
        assert not any(k.startswith("rest/") for k in heads)

        store.delete(key)
        monkeypatch.setattr(store, "listed_subset", listed)
        assert push.missing(target, cid, snap) == [key]
        monkeypatch.setattr(store, "listed_subset", lambda *args: None)
        with pytest.raises(FdlError, match="missing Iceberg metadata .*data.avro"):
            publish.publish(project, target, cid)
        assert store.read("datapackage.json") is None


def test_small_upload_checks_conflicting_winner(tmp_path):
    from moto import mock_aws
    from fdl import host
    from fdl.disk import sha256_file
    from fdl.store import S3Store

    with mock_aws():
        store = S3Store("fdl-test", "ds", "us-east-1", access_key_id="test", secret_access_key="test")
        store.client.create_bucket(Bucket="fdl-test")
        target = host.Host("test", "https://example.org/demo/", store)
        key = "tables/main/demo/sample.parquet"
        path = tmp_path / "sample.parquet"
        path.write_bytes(b"first")
        assert store.upload(key, path, None)
        path.write_bytes(b"other")
        with pytest.raises(FdlError, match="different content"):
            host.place(target, key, 5, f"sha256:{sha256_file(path)}", None, path, {})
        assert store.read(key).bytes == b"first"
