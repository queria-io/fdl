"""Recovery must not expose incomplete snapshots or delete a restored version."""

from pathlib import Path

import pytest

from fdl import expire, publish, versions
from fdl.errors import FdlError
from fdl.host import open_host
from fdl.project import Project
from fdl.semver import Version
from test_lifecycle_full import ducklake, fdl, first_key, project, read_json, run, write_json


def test_repair_rechecks_interrupted_catalog_before_listing(tmp_path, monkeypatch):
    root = project(tmp_path)
    site = tmp_path / "site"
    fdl(root, ["publish"])
    index = site / "datapackage.json"
    original = index.read_bytes()
    source = root / "datapackage.json"
    write_json(source, {**read_json(source), "title": "second"})
    cid = fdl(root, ["commit"]).strip()
    fdl(root, ["push", cid])
    writer = Project(root)

    def interrupt(*args):
        raise FdlError("interrupted after reservation")

    with monkeypatch.context() as patch:
        patch.setattr(versions, "write_list", interrupt)
        with pytest.raises(FdlError, match="after reservation"):
            publish.publish(writer, open_host(writer), cid)

    record = site / "releases/1.0.1.json"
    reserved = record.read_bytes()
    assert index.read_bytes() == original
    assert "repair" in run(root, ["publish", cid]).stderr
    for path in (
        site / "rest" / cid / "v1/config",
        site / first_key(site, cid, "main.t"),
        site / "catalog" / cid / "main.t/metadata/v1.metadata.json",
    ):
        saved = path.read_bytes()
        path.write_bytes(b"{}")
        assert run(root, ["host", "repair"]).returncode != 0
        assert index.read_bytes() == original and record.read_bytes() == reserved
        path.write_bytes(saved)
    fdl(root, ["host", "repair"])
    fixed = index.read_bytes()
    assert "1.0.1" in fdl(root, ["publish", cid])
    assert index.read_bytes() == fixed
    assert [v["name"] for v in read_json(index)["resources"]] == ["1.0.0", "1.0.1"]


def test_expiration_resume_preserves_restored_deletes(tmp_path: Path, monkeypatch):
    root = ducklake(tmp_path, 0, "CREATE TABLE l.main.a AS SELECT unnest([1,2,3]) n; DELETE FROM l.main.a WHERE n=2")
    site = tmp_path / "site"
    fdl(root, ["publish"])
    src = root / "datapackage.json"
    write_json(src, {**read_json(src), "title": "next"})
    fdl(root, ["publish"])
    restored = fdl(root, ["restore", "1.0.0", "-m", "restored"]).strip()
    fdl(root, ["publish", restored])
    host = open_host(Project(root))
    first, second, last = versions.version_list(host)
    assert last.commit == restored
    before = {v.commit: v.manifest(host).tables for v in (second, last)}
    assert before[restored]["main.a"][0].vector_rows == 1

    def stop(*args):
        raise FdlError("interrupted after checkpoint")

    with monkeypatch.context() as patch:
        patch.setattr(expire, "_delete_catalog", stop)
        with pytest.raises(FdlError, match="after checkpoint"):
            expire.expire(host, [Version.parse("1.0.0")], True, False)
    assert (site / "expiration" / f"{first.commit}.json").is_file()
    fdl(root, ["host", "expire", "1.0.0", "--yes", "--resume"])
    assert not (site / first.path).exists()
    assert not (site / "catalog" / first.commit).exists()
    assert not (site / "rest" / first.commit).exists()
    (site / "datapackage.json").unlink()
    fdl(root, ["host", "repair"])
    for entry in versions.version_list(host):
        if entry.commit == first.commit:
            assert not entry.is_active()
        else:
            assert entry.is_active()
            assert entry.manifest(host).tables == before[entry.commit]
            assert str(entry.number) in fdl(root, ["publish", entry.commit])


def test_two_publishers_of_one_snapshot_reserve_one_number(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    root = project(tmp_path)
    site = tmp_path / "site"
    cid = fdl(root, ["commit"]).strip()
    fdl(root, ["push", cid])
    ready = Barrier(2)

    def publish_once():
        writer = Project(root)
        host = open_host(writer)
        ready.wait(timeout=30)
        return str(publish.publish(writer, host, cid))

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(publish_once) for _ in range(2)]
        assert [job.result() for job in jobs] == ["1.0.0", "1.0.0"]
    record = read_json(site / "releases/1.0.0.json")
    assert record["fdl:commit"] == cid
    assert read_json(site / "datapackage.json")["resources"] == [record]
    assert not (site / "releases/1.0.1.json").exists()
