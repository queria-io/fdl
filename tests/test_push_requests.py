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
    cli.main(["add", "items.csv"])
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


@pytest.fixture
def pushed_items(tmp_path, monkeypatch):
    root = tmp_path / "project"
    site = tmp_path / "site"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("FDL_AUTHOR_NAME", "Test")
    cli.main(["init", "--name", "demo"])
    cli.main(["host", "add", str(site), "--url", "https://example.org/demo/"])
    (root / "items.csv").write_text("id\n1\n2\n3\n")
    cli.main(["add", "items.csv"])
    (root / "delete.sql").write_text("DELETE FROM lake.main.items WHERE id = 2")
    cli.main(["sql", "delete.sql"])
    cli.main(["commit", "-m", "initial"])
    cid = Project(root).head()
    cli.main(["push", cid])
    assert b'"fdl:files"' not in (site / f"datapackage-{cid}.json").read_bytes()
    return site, cid


@pytest.mark.parametrize("target", [
    "catalog/{cid}/main.items/metadata/data.avro",
    "rest/{cid}/v1/namespaces/main/tables/items",
    "rest/{cid}/v1/namespaces/main/tables/index.html",
    "rest/{cid}/v1/namespaces/main/index.html",
    "rest/{cid}/v1/namespaces/index.html",
    "rest/{cid}/v1/config",
    "different_schema",
    "different_position",
    "different_bound",
])
def test_publish_checks_iceberg_before_reserving_version(pushed_items, target):
    import json

    from fdl import local, table

    site, cid = pushed_items
    folder = site / f"catalog/{cid}/main.items"
    if target == "different_schema":
        # Metadata and REST agree with each other but not the frozen schema.
        path = folder / "metadata/v1.metadata.json"
        original = path.read_bytes()
        response = site / f"rest/{cid}/v1/namespaces/main/tables/items"
        old_response = response.read_bytes()
        doc = json.loads(original)
        doc["last-column-id"] += 1
        path.write_text(json.dumps(doc))
        response.write_text(json.dumps({**json.loads(old_response), "metadata": doc}))
    elif target == "different_position":
        # Valid CRC and cardinality, but hiding a different row.
        path = folder / "data/deletes.puffin"
        original = path.read_bytes()
        old = table.deletion_vector([1])
        assert original.count(old) == 1
        path.write_bytes(original.replace(old, table.deletion_vector([0])))
    elif target == "different_bound":
        # Preserve valid Avro and lengths so only the statistics differ.
        path = folder / "metadata/data.avro"
        original = path.read_bytes()
        meta, entries = local._read_avro(original, "data")
        field = entries[0]["data_file"]["lower_bounds"][0]
        field["value"] = (2).to_bytes(len(field["value"]), "little")
        table._write_manifest_avro(path, json.loads(meta["schema"]), "data", entries)
        listing = folder / "metadata/snap-1.avro"
        old_listing = listing.read_bytes()
        info, manifests = local._read_avro(old_listing, "list")
        manifests[0]["manifest_length"] = path.stat().st_size
        table._write_manifest_list_avro(
            listing, int(info["snapshot-id"]), int(info["sequence-number"]), manifests
        )
    else:
        path = site / target.format(cid=cid)
        original = path.read_bytes()
        path.write_bytes(b"{}".ljust(len(original)))
    with pytest.raises(SystemExit):
        cli.main(["publish", cid])
    assert not (site / "datapackage.json").exists()
    assert not (site / "releases/1.0.0.json").exists()
    path.write_bytes(original)
    if target == "different_bound":
        listing.write_bytes(old_listing)
    if target == "different_schema":
        response.write_bytes(old_response)
    cli.main(["publish", cid])
    assert (site / "datapackage.json").is_file()
