"""Publish checks are scoped to one attempt under one writer lock."""

import json
from pathlib import Path

import pytest

from fdl import cli, host, publish, versions
from fdl.errors import FdlError
from fdl.project import Project
from fdl.store import LocalStore


@pytest.fixture
def pushed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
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
    cli.main(["commit", "-m", "initial"])
    cid = project.head()
    assert cid
    cli.main(["push", cid])
    # The frozen, catalog-only encoding requires reading the actual remote
    # Iceberg files during publish, even after a successful push.
    (site / f"datapackage-{cid}.json").write_bytes(
        (project.commit_dir(cid) / "datapackage.json").read_bytes()
    )
    target = host.open_host(project)
    assert isinstance(target.store, LocalStore)
    return project, cid, target, site


def test_new_release_reuses_only_reads_under_the_lock(pushed, monkeypatch):
    project, cid, target, site = pushed
    store = target.store
    reads, probes = [], []
    read = store.read
    matches = store.matches

    def count_read(key):
        reads.append(key)
        return read(key)

    def count_probe(key, *args):
        probes.append(key)
        return matches(key, *args)

    monkeypatch.setattr(store, "read", count_read)
    monkeypatch.setattr(store, "matches", count_probe)
    assert str(publish.publish(project, target, cid)) == "1.0.0"
    data = f"catalog/{cid}/main.items/metadata/data.avro"
    assert data in reads and data not in probes
    assert any(key.startswith("tables/") for key in probes)
    assert not any(key.startswith("rest/v1/") for key in probes)
    assert reads.count("datapackage.json") == 1
    assert probes.count("releases/1.0.0.json") == 1
    assert (site / "releases/1.0.0.json").is_file()


def test_conflict_rechecks_even_previously_read_objects(pushed, monkeypatch):
    project, cid, target, site = pushed
    data = site / f"catalog/{cid}/main.items/metadata/data.avro"

    def lose_race(store, current, doc):
        # Simulate an independent conflict without leaving an unindexed reservation.
        (site / "releases/1.0.0.json").unlink()
        data.unlink()
        return False

    monkeypatch.setattr(versions, "write_list", lose_race)
    with pytest.raises(FdlError, match="missing Iceberg metadata .*data.avro"):
        publish.publish(project, target, cid)
    assert not (site / "datapackage.json").exists()
    assert not (site / "releases/1.0.0.json").exists()


def test_interrupted_reservation_leaves_index_unpublished(pushed, monkeypatch):
    project, cid, target, site = pushed
    create = target.store.create

    def interrupt(key, body):
        if key.startswith("releases/"):
            raise FdlError("interrupted")
        return create(key, body)

    monkeypatch.setattr(target.store, "create", interrupt)
    with pytest.raises(FdlError, match="interrupted"):
        publish.publish(project, target, cid)
    assert not (site / "datapackage.json").exists()
    monkeypatch.setattr(target.store, "create", create)
    assert str(publish.publish(project, target, cid)) == "1.0.0"
    index = (site / "datapackage.json").read_bytes()
    assert json.loads((site / "releases/1.0.0.json").read_bytes()) == json.loads(index)["resources"][0]
