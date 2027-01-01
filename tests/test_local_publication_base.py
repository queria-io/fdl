"""Opt-in local comparison must never authorize publication."""

from pathlib import Path

import pytest

from fdl import cli, host, versions
from fdl.errors import FdlError
from fdl.project import Project
from fdl.store import LocalStore


@pytest.fixture
def published(tmp_path, monkeypatch):
    root = tmp_path / "work"
    site = tmp_path / "site"
    root.mkdir()
    site.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("FDL_AUTHOR_NAME", "Test")
    monkeypatch.setenv("FDL_SHARE_ICEBERG", "1")
    monkeypatch.delenv("FDL_REUSE_LOCAL_SNAPSHOT", raising=False)
    cli.main(["init", "--name", "demo"])
    cli.main(["host", "add", str(site), "--url", "https://example.org/demo/"])
    project = Project(root)
    project.write_source({**project.source(), "licenses": ["CC0-1.0"]})
    Path("items.csv").write_text("id\n1\n")
    cli.main(["table", "add", "items.csv"])
    cli.main(["publish", "-m", "first"])
    return project, site


def test_no_change_checks_the_descriptor_and_history(published, monkeypatch, capsys):
    project, site = published
    cid = project.head()
    reads = []
    read = LocalStore.read

    def record(store, key):
        if store.root == site:
            reads.append(key)
        return read(store, key)

    monkeypatch.setattr(LocalStore, "read", record)
    for flag in ("0", "yes", "1"):
        monkeypatch.setenv("FDL_REUSE_LOCAL_SNAPSHOT", flag)
        reads.clear()
        cli.main(["publish", "-m", "same"])
        assert "nothing to publish" in capsys.readouterr().out
        assert reads.count("datapackage.json") == 1
        assert reads.count(f"datapackage-{cid}.json") == 1
        assert sum(k.startswith(("catalog/", "rest/")) for k in reads) == (0 if flag == "1" else 4)
        assert project.head() == cid
    (site / "releases/1.0.0.expired.json").write_text("{}")
    with pytest.raises(SystemExit):
        cli.main(["publish"])
    assert "invalid releases/1.0.0.expired.json" in capsys.readouterr().err


def test_changed_publication_still_validates_the_host(published, monkeypatch, capsys):
    project, site = published
    listing = (site / "datapackage.json").read_bytes()
    next((site / "catalog/shared").rglob("data.avro")).unlink()
    monkeypatch.setenv("FDL_REUSE_LOCAL_SNAPSHOT", "1")
    cli.main(["publish"])
    assert "nothing to publish" in capsys.readouterr().out
    Path("items.fdl.yml").write_text("table: main.items\ndescription: Changed\n")
    with pytest.raises(SystemExit):
        cli.main(["publish", "-m", "edit"])
    assert "missing Iceberg metadata" in capsys.readouterr().err
    assert (site / "datapackage.json").read_bytes() == listing
    assert not (site / f"datapackage-{project.head()}.json").exists()


def test_local_comparison_never_substitutes_for_a_descriptor(published, monkeypatch):
    project, site = published
    target = host.open_host(project)
    listed = versions.version_list(target)
    monkeypatch.setenv("FDL_REUSE_LOCAL_SNAPSHOT", "1")
    key = site / listed[0].path
    original = key.read_bytes()
    key.write_bytes(original + b" ")
    with pytest.raises(FdlError, match="SHA-256 mismatch"):
        versions.publication_base(target, listed, project)
    key.unlink()
    with pytest.raises(FdlError, match="missing published manifest"):
        versions.publication_base(target, listed, project)
    key.write_bytes(original)
    local = project.commit_dir(project.head()) / "datapackage.json"
    local.write_bytes(original + b" ")
    assert versions.publication_base(target, listed, project)[1].catalog
    local.write_bytes(original)
    next((local.parent / "catalog").rglob("data.avro")).write_bytes(b"broken")
    with pytest.raises(FdlError):
        versions.publication_base(target, listed, project)


def test_first_attempt_evidence_cannot_survive_a_conflict(published, monkeypatch):
    from fdl import publish

    project, site = published
    target = host.open_host(project)
    Path("items.fdl.yml").write_text("table: main.items\ndescription: Changed\n")
    cli.main(["commit", "-m", "edit"])
    cid = project.head()
    before = (site / "datapackage.json").read_bytes()

    def conflict(store, current, doc):
        (site / f"catalog/shared/{cid}/main.items/metadata/data.avro").unlink()
        return False

    monkeypatch.setattr(versions, "write_list", conflict)
    with pytest.raises(FdlError, match="missing Iceberg metadata .*data.avro"):
        publish.publish(project, target, cid, on_push=lambda: None)
    assert (site / "datapackage.json").read_bytes() == before


def test_verified_local_head_is_opened_once_per_comparison(published, monkeypatch):
    project, _ = published
    opened = []
    original = Project.commit_manifest

    def record(self, commit_id):
        opened.append(commit_id)
        return original(self, commit_id)

    monkeypatch.setattr(Project, "commit_manifest", record)
    monkeypatch.setenv("FDL_REUSE_LOCAL_SNAPSHOT", "1")
    for _ in range(2):
        opened.clear()
        cli.main(["publish"])
        assert opened == [project.head()]
