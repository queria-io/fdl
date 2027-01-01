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
    assert not any(key.startswith("releases/") for key in reads)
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
            return key.startswith("rest/v1/")

        def read(self, key):
            return None

    catalog = rest.Catalog()
    catalog.add("main.items", "https://example.org/metadata", {})
    with pytest.raises(FdlError, match="missing .* after conditional write"):
        catalog.write(Remote(), "id")
    assert len(written) == 2
    assert all(key.endswith("/tables/items") for key in written)


@pytest.mark.parametrize("target", [
    "catalog/{cid}/main.items/metadata/data.avro",
    "rest/{cid}/v1/namespaces/main/tables/items",
    "rest/v1/{cid}/namespaces/main/tables/items",
    "rest/{cid}/v1/namespaces/main/tables/index.html",
    "rest/{cid}/v1/config",
])
def test_publish_checks_iceberg_even_with_compatibility_inventory(tmp_path, monkeypatch, target):
    root = tmp_path / "project"
    site = tmp_path / "site"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("FDL_AUTHOR_NAME", "Test")
    cli.main(["init", "--name", "demo"])
    cli.main(["host", "add", str(site), "--url", "https://example.org/demo/"])
    (root / "items.csv").write_text("id\n1\n")
    cli.main(["table", "add", "items.csv"])
    cli.main(["commit", "-m", "initial"])
    cid = Project(root).head()
    cli.main(["push", cid])
    assert b'"fdl:files"' in (site / f"datapackage-{cid}.json").read_bytes()
    path = site / target.format(cid=cid)
    data = path.read_bytes()
    path.write_bytes(b"{}" + b" " * (len(data) - 2))
    with pytest.raises(SystemExit):
        cli.main(["publish", cid])
    assert not (site / "datapackage.json").exists()
    path.write_bytes(data)
    cli.main(["publish", cid])
    assert (site / "datapackage.json").exists()
