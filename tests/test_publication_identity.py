"""A destination cannot mix packages, including before its first publication."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from shutil import copyfile

import pytest

from fdl import publish
from fdl.errors import FdlError
from fdl.host import open_host
from fdl.project import Project
from test_lifecycle_full import fdl, read_json, run, write_json


def package(root: Path) -> str:
    fdl(root, ["init", "--name", "analysis"])
    fdl(root, ["host", "add", "../site"])
    path = root / "datapackage.json"
    doc = read_json(path)
    doc["resources"] = [{"name": "model", "path": "model.sql"}]
    write_json(path, doc)
    (root / "model.sql").write_text(f"SELECT '{root.name}'", encoding="utf-8")
    return fdl(root, ["commit", "-m", "initial"]).strip()


def contents(site: Path) -> dict[Path, bytes]:
    return {file.relative_to(site): file.read_bytes() for file in site.rglob("*") if file.is_file()}


@pytest.mark.parametrize("legacy", [False, True])
def test_different_id_cannot_push_or_publish(tmp_path: Path, legacy: bool) -> None:
    a, b, site = tmp_path / "a", tmp_path / "b", tmp_path / "site"
    first, second = package(a), package(b)
    fdl(a, ["push", first])
    fdl(a, ["publish", first])
    index = site / "datapackage.json"
    if legacy:
        (site / "commits/ID").unlink()
        old = read_json(index)
        del old["id"]
        write_json(index, old)

    before = contents(site)
    result = run(b, ["push", second])
    assert result.returncode != 0 and "dataset id mismatch" in result.stderr
    assert contents(site) == before

    # Simulate a commit staged before the host was claimed, then bypass auto-push.
    copyfile(b / ".fdl/commits" / second / "datapackage.json", site / f"datapackage-{second}.json")
    before = contents(site)
    project = Project(b)
    with pytest.raises(FdlError, match="dataset id mismatch"):
        publish.publish(project, open_host(project), second)
    assert contents(site) == before

    fdl(a, ["push", first])
    fdl(a, ["publish", first])
    assert contents(site) == before
    (a / "model.sql").write_text("SELECT 3", encoding="utf-8")
    next_commit = fdl(a, ["commit", "-m", "next"]).strip()
    fdl(a, ["push", next_commit])
    fdl(a, ["publish", next_commit])
    assert read_json(index)["id"] == read_json(a / "datapackage.json")["id"]
    assert len(read_json(index)["resources"]) == 2


def test_two_first_pushes_cannot_mix_ids(tmp_path: Path) -> None:
    site = tmp_path / "site"
    projects = [tmp_path / "a", tmp_path / "b"]
    commits = [package(p) for p in projects]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda p: run(p, ["push"]), projects))
    assert sum(result.returncode == 0 for result in results) == 1
    winner = next(i for i in range(2) if results[i].returncode == 0)
    assert "dataset id mismatch" in results[1 - winner].stderr
    assert not (site / "datapackage.json").exists()
    assert not (site / f"datapackage-{commits[1 - winner]}.json").exists()
    root = projects[winner]
    assert read_json(site / "commits/ID") == {"id": read_json(root / "datapackage.json")["id"], "name": "analysis"}
    fdl(root, ["publish", commits[winner]])
    assert read_json(site / "datapackage.json")["id"] == read_json(root / "datapackage.json")["id"]


def test_index_id_cannot_override_the_latest_manifest_or_reservation(tmp_path: Path) -> None:
    a, b, site = tmp_path / "a", tmp_path / "b", tmp_path / "site"
    first, second = package(a), package(b)
    fdl(a, ["push", first])
    fdl(a, ["publish", first])
    index = site / "datapackage.json"
    original = read_json(index)
    wrong = read_json(b / "datapackage.json")["id"]
    write_json(index, {**original, "id": wrong})
    before = contents(site)
    failed = run(b, ["push", second])
    assert failed.returncode != 0 and "latest manifest" in failed.stderr
    assert contents(site) == before
    write_json(index, original)
    (site / "commits/ID").write_text(wrong, encoding="utf-8")
    before = contents(site)
    failed = run(a, ["publish", first])
    assert failed.returncode != 0 and "first push" in failed.stderr
    assert contents(site) == before


def test_name_bound_before_publication_and_through_repair(tmp_path: Path) -> None:
    root, site = tmp_path / "a", tmp_path / "site"
    first = package(root)
    fdl(root, ["push"])
    source = root / "datapackage.json"
    original = read_json(source)
    write_json(source, {**original, "name": "other"})
    (root / "model.sql").write_text("SELECT 2", encoding="utf-8")
    renamed = fdl(root, ["commit", "-m", "rename"]).strip()
    before = contents(site)
    assert "name mismatch" in run(root, ["push", renamed]).stderr
    assert contents(site) == before
    write_json(source, original)
    fdl(root, ["publish", first])
    (site / "datapackage.json").unlink()
    fdl(root, ["host", "repair"])
    before = contents(site)
    assert "name mismatch" in run(root, ["publish", renamed]).stderr
    assert contents(site) == before


def test_recorded_release_cannot_be_rebound(tmp_path: Path) -> None:
    root, site = tmp_path / "a", tmp_path / "site"
    first = package(root)
    fdl(root, ["publish", first])
    (root / "model.sql").write_text("SELECT 2", encoding="utf-8")
    fdl(root, ["publish"])
    path = site / "datapackage.json"
    index = read_json(path)
    older, current = index["resources"]
    for key in ("path", "hash", "fdl:commit"):
        older[key], current[key] = current[key], older[key]
    write_json(path, index)
    before = contents(site)
    for args in (["push"], ["publish", first], ["host", "expire", "1.0.0", "--yes"]):
        assert "conflicts with" in run(root, args).stderr
        assert contents(site) == before
    fdl(root, ["host", "repair"])
    assert read_json(path)["resources"][0]["fdl:commit"] == first
    for field in ("fdl:version", "fdl:commit"):
        index = read_json(path)
        index["resources"][1][field] = index["resources"][0][field]
        write_json(path, index)
        assert "duplicate" in run(root, ["url"]).stderr
        fdl(root, ["host", "repair"])
