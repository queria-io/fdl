"""Upgrade an existing URL without changing the historical releases."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from fdl import migration, versions
from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.host import open_host
from fdl.project import Project
from test_legacy_reader import row
from test_lifecycle_full import fdl, project, read_json, run, write_json


def setup_history(tmp_path: Path):
    root = project(tmp_path)
    cid = fdl(root, ["commit"]).strip()
    site = tmp_path / "site"
    source = read_json(root / "datapackage.json")
    (site / "commits").mkdir(parents=True)
    (site / "releases").mkdir()
    old = row(1, "1.0.0", old=True)
    old["path"] = f"commits/{old['fdl:commit']}.json"
    write_json(site / old["path"], {
        "fdl:id": source["id"], "name": source["name"], "fdl:commit": old["fdl:commit"],
        "resources": [{"name": "main.t", "fdl:files": []}],
    })
    old["hash"] = "sha256:" + sha256_bytes((site / old["path"]).read_bytes())
    write_json(site / "releases/1.0.0.json", old)
    withdrawn = row(2, "2.0.0", old=True)
    write_json(site / "releases/2.0.0.json", withdrawn)
    marker = {"fdl:withdrawn": "retired"}
    write_json(site / "releases/2.0.0.withdrawn.json", marker)
    withdrawn.update(marker)
    del withdrawn["hash"], withdrawn["fdl:catalog"]
    index = site / "datapackage.json"
    write_json(index, {"profile": "data-package-catalog", "name": source["name"], "resources": [old, withdrawn]})
    args = ["host", "migrate", "--id", source["id"], "--index-sha256", sha256_bytes(index.read_bytes())]
    return root, site, index, args, cid


def test_upgrade_and_expire(tmp_path):
    root, site, index, args, cid = setup_history(tmp_path)
    rows = read_json(index)["resources"]
    before = {p: p.read_bytes() for p in site.rglob("*") if p.is_file()}
    assert "3.0.0" in fdl(root, args)
    assert before == {p: p.read_bytes() for p in site.rglob("*") if p.is_file()}
    assert "host migrate" in run(root, ["push"]).stderr
    assert "3.0.0" in fdl(root, args + ["--yes"])
    mixed = index.read_bytes()
    assert "3.0.0" in fdl(root, args + ["--yes"])
    assert index.read_bytes() == mixed
    assert read_json(index)["resources"][:-1] == rows
    assert read_json(site / "releases/3.0.0.json")["previous"] == "2.0.0"
    index.unlink()
    fdl(root, ["host", "repair"])
    assert index.read_bytes() == mixed
    source = root / "datapackage.json"
    write_json(source, {**read_json(source), "title": "edit"})
    assert "3.0.1" in fdl(root, ["publish"])
    assert "legacy" in run(root, ["host", "expire", "1.0.0", "--yes"]).stderr
    for flags in ([], ["--yes"]):
        result = run(root, ["host", "expire", "3.0.0", *flags])
        assert result.returncode == 0
        assert "legacy history protects all shared files" in result.stderr
    assert not (site / f"datapackage-{cid}.json").exists()
    index.unlink()
    fdl(root, ["host", "repair"])
    assert read_json(index)["resources"][:2] == rows
    assert all(p.read_bytes() == data for p, data in before.items() if p != index)


def test_verify_before_writing(tmp_path):
    root, site, index, args, _ = setup_history(tmp_path)
    original = index.read_bytes()
    for i, replacement in [(3, "019b57a2-0000-7000-8000-000000000001"), (5, "a" * 64)]:
        invalid = args.copy()
        invalid[i] = replacement
        assert run(root, invalid + ["--yes"]).returncode
    for path in (site / "releases/1.0.0.json", site / "releases/2.0.0.withdrawn.json",
                 site / read_json(index)["resources"][0]["path"]):
        content = path.read_bytes()
        path.unlink()
        assert run(root, args + ["--yes"]).returncode
        path.write_bytes(content + b" " if path.parent.name == "commits" else b"{}")
        assert run(root, args + ["--yes"]).returncode
        path.write_bytes(content)
    assert not (site / migration.KEY).exists()
    assert index.read_bytes() == original


def test_interrupted_first_release(tmp_path, monkeypatch):
    root, site, index, args, cid = setup_history(tmp_path)
    original = index.read_bytes()
    proj = Project(root)
    with monkeypatch.context() as patch:
        patch.setattr(versions, "write_list", lambda *args: False)
        with pytest.raises(FdlError, match="index changed"):
            migration.migrate(proj, open_host(proj), cid, args[3], args[5], True)
    assert index.read_bytes() == original
    record = site / "releases/3.0.0.json"
    reserved = record.read_bytes()
    config = site / "rest" / cid / "v1/config"
    raw = config.read_bytes()
    config.unlink()
    assert "config" in run(root, args).stderr
    assert run(root, ["host", "repair"]).returncode
    assert index.read_bytes() == original
    config.write_bytes(raw)
    assert "3.0.0" in fdl(root, args)
    assert index.read_bytes() == original
    assert "3.0.0" in fdl(root, args + ["--yes"])
    assert record.read_bytes() == reserved
    assert len(read_json(index)["resources"]) == 3


def test_concurrent_migrations(tmp_path):
    root, site, index, args, cid = setup_history(tmp_path)
    def attempt(_):
        proj = Project(root)
        try:
            return str(migration.migrate(proj, open_host(proj), cid, args[3], args[5], True))
        except FdlError as exc:
            assert "lock" in str(exc)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert "3.0.0" in list(pool.map(attempt, range(2)))
    assert len(read_json(index)["resources"]) == 3


def test_preserve_legacy_prefix_and_require_records(tmp_path):
    root, site, index, args, cid = setup_history(tmp_path)
    fdl(root, args + ["--yes"])
    original = index.read_bytes()
    truncated = read_json(index)
    truncated["resources"].pop(0)
    write_json(index, truncated)
    assert run(root, ["push", cid]).returncode
    fdl(root, ["host", "repair"])
    assert index.read_bytes() == original

    appended = read_json(index)
    extra = row(4, "3.0.1", old=True)
    appended["resources"].append(extra)
    write_json(index, appended)
    write_json(site / "releases/3.0.1.json", extra)
    assert run(root, ["push", cid]).returncode
    assert run(root, ["host", "repair"]).returncode
    assert read_json(index) == appended
    (site / "releases/3.0.1.json").unlink()
    index.write_bytes(original)
    (site / "releases/1.0.0.json").unlink()
    assert run(root, ["host", "repair"]).returncode
    assert run(root, ["host", "expire", "3.0.0", "--yes"]).returncode
    assert index.read_bytes() == original


@pytest.mark.parametrize("lost", ["checkpoint", "index", "neither"])
def test_repair_cannot_revive_interrupted_expiration(tmp_path, monkeypatch, lost):
    from fdl import expire
    from fdl.semver import Version

    root, site, index, args, _ = setup_history(tmp_path)
    fdl(root, args + ["--yes"])
    package = root / "datapackage.json"
    write_json(package, {**read_json(package), "title": "next"})
    fdl(root, ["publish"])

    def interrupt(*args):
        raise FdlError("interrupted before deleting the catalog")

    with monkeypatch.context() as patch:
        patch.setattr(expire, "_delete_catalog", interrupt)
        with pytest.raises(FdlError, match="interrupted"):
            expire.expire(open_host(Project(root)), [Version.parse("3.0.0")], True, False)
    retired = index.read_bytes()
    marker = site / "releases/3.0.0.expired.json"
    saved = marker.read_bytes()
    marker.unlink()
    checkpoint = site / "expiration" / (read_json(index)["resources"][2]["fdl:commit"] + ".json")
    if lost == "checkpoint":
        checkpoint.unlink()
    if lost == "index":
        index.unlink()
    assert "restore it before repair" in run(root, ["host", "repair"]).stderr
    if lost == "index":
        assert not index.exists()
    else:
        assert index.read_bytes() == retired
    marker.write_bytes(saved)
    fdl(root, ["host", "repair"])
    assert index.read_bytes() == retired


def test_migration_needs_an_active_verified_release(tmp_path):
    root, site, index, args, _ = setup_history(tmp_path)
    listing = read_json(index)
    first = listing["resources"][0]
    marker = {"fdl:withdrawn": "removed"}
    write_json(site / "releases/1.0.0.withdrawn.json", marker)
    first.update(marker)
    del first["hash"], first["fdl:catalog"]
    write_json(index, listing)
    before = index.read_bytes()
    args[-1] = sha256_bytes(before)
    assert "no version is published" in run(root, args + ["--yes"]).stderr
    assert index.read_bytes() == before
    assert not (site / migration.KEY).exists()
    assert not (site / "commits/ID").exists()


def test_replayed_migration_rechecks_published_snapshots(tmp_path):
    root, site, index, args, cid = setup_history(tmp_path)
    fdl(root, args + ["--yes"])
    before = index.read_bytes()
    rows = read_json(index)["resources"]
    for path in (site / rows[0]["path"], site / rows[-1]["path"], site / "rest" / cid / "v1/config"):
        content = path.read_bytes()
        path.unlink()
        for flags in ([], ["--yes"]):
            result = run(root, args + flags)
            assert result.returncode != 0, result.stdout
            assert path.name in result.stderr
            assert not path.exists() and index.read_bytes() == before
        path.write_bytes(content)
    assert "3.0.0" in fdl(root, args + ["--yes"])
