"""Only a matching size checked under the same writer lock can replace a probe."""

from pathlib import Path

import pytest

from fdl import cli, host, publish, push, versions
from fdl.errors import FdlError
from fdl.project import Project


@pytest.fixture
def draft(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("FDL_AUTHOR_NAME", "Test")
    cli.main(["init", "--name", "demo"])
    cli.main(["host", "add", str(site), "--url", "https://example.org/demo/"])
    project = Project(root)
    project.write_source({**project.source(), "licenses": ["CC0-1.0"]})
    Path("items.csv").write_text("id\n1\n")
    cli.main(["table", "add", "items.csv"])
    cli.main(["commit", "--profile", "-m", "first"])
    return project, host.open_host(project), site


def _describe(project, target):
    publish.publish(project, target, project.head(), on_push=lambda: None)
    Path("items.fdl.yml").write_text("table: main.items\ndescription: Items\n")
    cli.main(["commit", "--profile", "-m", "describe"])
    return project.head()


def test_one_check_per_existing_file_in_joint_publish(draft, monkeypatch):
    project, target, site = draft
    cid = _describe(project, target)
    probes = []
    matches = target.store.matches

    def count(key, digest, size):
        if key.startswith(("tables/", "profiles/")):
            probes.append((key, digest, size))
        return matches(key, digest, size)

    monkeypatch.setattr(target.store, "matches", count)
    publish.publish(project, target, cid, on_push=lambda: None)
    assert len(probes) == 2
    assert {key.split("/")[0] for key, _, _ in probes} == {"tables", "profiles"}
    assert all(digest is None and (site / key).stat().st_size == size for key, digest, size in probes)

    # A later invocation cannot rely on the earlier lock holder's checks.
    next(site.rglob("*.parquet")).write_bytes(b"short")
    with pytest.raises(FdlError, match="missing or incomplete"):
        publish.publish(project, target, cid)


def test_new_upload_still_requires_a_check(draft):
    project, target, site = draft

    def truncate():
        next(site.rglob("*.parquet")).write_bytes(b"short")

    with pytest.raises(FdlError, match="missing or incomplete"):
        publish.publish(project, target, project.head(), on_push=truncate)
    assert not (site / "datapackage.json").exists()


def test_conflict_discards_previously_verified_sizes(draft, monkeypatch):
    project, target, site = draft
    cid = _describe(project, target)
    before = (site / "datapackage.json").read_bytes()

    def conflict(store, current, data):
        (site / "releases/1.0.1.json").unlink()
        next(site.rglob("*.parquet")).unlink()
        return False

    monkeypatch.setattr(versions, "write_list", conflict)
    with pytest.raises(FdlError, match="missing or incomplete"):
        publish.publish(project, target, cid, on_push=lambda: None)
    assert (site / "datapackage.json").read_bytes() == before


def test_hash_check_is_not_a_size_check(draft):
    project, target, site = draft
    cid = project.head()
    push.push(project, target, cid)
    snap = project.commit_manifest(cid)
    file = snap.tables["main.items"][0].file
    sizes = {}
    host.place(
        target, file.path, file.require_bytes(), file.hash, file.mediatype,
        project.root / file.path, {}, verified_sizes=sizes,
    )
    assert sizes == {}
    sizes[file.path] = file.require_bytes()
    file.bytes += 1
    assert push.missing(target, cid, snap, verified_sizes=sizes) == [file.path]


@pytest.mark.parametrize("change_record", [False, True])
def test_latest_snapshot_reused_only_for_same_entry(draft, monkeypatch, change_record):
    import json
    project, target, site = draft
    first = project.head()
    cid = _describe(project, target)
    reads = []
    read = target.store.read

    def counted(key):
        reads.append(key)
        return read(key)

    monkeypatch.setattr(target.store, "read", counted)
    publish.publish(project, target, cid, on_push=lambda: None)
    assert reads.count(f"datapackage-{first}.json") == 1

    Path("items.fdl.yml").write_text("table: main.items\ndescription: Changed again\n")
    cli.main(["commit", "--profile", "-m", "next"])

    def change_digest():
        path = site / "datapackage.json"
        data = json.loads(path.read_bytes())
        data["resources"][-1]["hash"] = "sha256:" + "0" * 64
        path.write_text(json.dumps(data))

        if change_record:
            # If both history sources agree, the descriptor must still fail.
            (site / "releases/1.0.1.json").write_text(json.dumps(dict(data["resources"][-1], previous="1.0.0")))

    error = "SHA-256 mismatch" if change_record else "conflicts with releases"
    with pytest.raises(FdlError, match=error):
        publish.publish(project, target, project.head(), on_push=change_digest)


def test_conflict_rechecks_history_even_if_list_unchanged(draft, monkeypatch):
    project, target, site = draft
    cid = _describe(project, target)
    before = (site / "datapackage.json").read_bytes()

    def conflict(store, current, data):
        (site / "releases/1.0.0.expired.json").write_text("{}")
        return False

    monkeypatch.setattr(versions, "write_list", conflict)
    with pytest.raises(FdlError, match="expired|inconsistent|invalid|repair"):
        publish.publish(project, target, cid, on_push=lambda: None)
    assert (site / "datapackage.json").read_bytes() == before


def test_rest_conflict_rechecks_namespace(draft, monkeypatch):
    project, target, site = draft
    cid = _describe(project, target)
    def conflict(store, current, data):
        (site / "releases/1.0.1.json").unlink()
        (site / "rest" / cid / "v1/namespaces/index.html").unlink()
        return False

    monkeypatch.setattr(versions, "write_list", conflict)
    with pytest.raises(FdlError, match="missing or incomplete"):
        publish.publish(project, target, cid, on_push=lambda: None)
