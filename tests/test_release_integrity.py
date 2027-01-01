"""The index is derived from release records and never creates them."""

from pathlib import Path

import pytest

from fdl.errors import FdlError
from fdl.host import open_host
from fdl.project import Project
from fdl.versions import Listed
from test_publication_identity import contents, fdl, package, read_json, run, write_json


@pytest.fixture
def history(tmp_path: Path) -> tuple[Path, Path]:
    root, site = tmp_path / "analysis", tmp_path / "site"
    fdl(root, ["publish", package(root)])
    for i in range(2):
        (root / "model.sql").write_text(f"SELECT {i}", encoding="utf-8")
        fdl(root, ["publish"])
    return root, site


def test_missing_middle_release_blocks_new_publication(history: tuple[Path, Path]) -> None:
    root, site = history
    index = site / "datapackage.json"
    original = read_json(index)
    damaged = read_json(index)
    damaged["resources"].pop(1)
    write_json(index, damaged)
    (root / "model.sql").write_text("SELECT 42", encoding="utf-8")
    before = contents(site)
    assert "fdl host repair" in run(root, ["publish"]).stderr
    assert contents(site) == before
    fdl(root, ["host", "repair"])
    assert read_json(index) == original


def test_repair_never_imports_an_unrecorded_version(history: tuple[Path, Path]) -> None:
    root, site = history
    index = site / "datapackage.json"
    original = read_json(index)
    forged = read_json(index)
    cid = "019a3c4e-7b2a-7000-8000-000000000002"
    fake = dict(original["resources"][0], name="0.9.0", path=f"datapackage-{cid}.json")
    fake["fdl:commit"] = cid
    forged["resources"].insert(0, fake)
    write_json(index, forged)
    assert "unrecorded version" in run(root, ["host", "repair"]).stderr
    assert not (site / "releases/0.9.0.json").exists()
    assert read_json(index) == forged


def test_invalid_expiration_cannot_poison_repair(history: tuple[Path, Path]) -> None:
    root, site = history
    mark = site / "releases/1.0.0.expired.json"
    for value in ({}, {"fdl:expired": None}, {"fdl:expired": "not-a-date"}):
        write_json(mark, value)
        before = contents(site)
        assert mark.name in run(root, ["host", "repair"]).stderr
        assert contents(site) == before


def test_only_one_version_number(history: tuple[Path, Path]) -> None:
    _, site = history
    index = read_json(site / "datapackage.json")
    entry = index["resources"][0]
    entry["fdl:version"] = "2.0.0"
    with pytest.raises(FdlError, match="fdl:version"):
        Listed.read(index)


def test_interrupted_publication_rebuilds_only_the_verified_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fdl import publish, versions

    root, site = tmp_path / "project", tmp_path / "site"
    commit = package(root)
    fdl(root, ["push", commit])
    project = Project(root)

    def interrupt(*args):
        raise FdlError("interrupted before index update")

    with monkeypatch.context() as patch:
        patch.setattr(versions, "write_list", interrupt)
        with pytest.raises(FdlError, match="interrupted"):
            publish.publish(project, open_host(project), commit)

    record = site / "releases/1.0.0.json"
    index = site / "datapackage.json"
    assert record.is_file() and not index.exists()
    manifest = site / f"datapackage-{commit}.json"
    saved = manifest.read_bytes()
    manifest.write_bytes(saved + b" ")
    assert "SHA-256" in run(root, ["host", "repair"]).stderr
    assert not index.exists()
    manifest.write_bytes(saved)
    fdl(root, ["host", "repair"])
    assert read_json(index)["resources"] == [read_json(record)]
    assert "1.0.0" in fdl(root, ["publish", commit])
