"""Shared Iceberg objects follow references across releases and interrupted expiration."""

import json
from pathlib import Path

import pytest

from fdl.errors import FdlError
from fdl.expire import expire
from fdl.host import Host
from fdl.semver import Version
from fdl.store import LocalStore
from test_lifecycle_full import fdl, file_url, local_host, project, read_json, uri_to_path, write_json


def _release(root: Path, *, publish: bool = True) -> str:
    cid = fdl(root, ["commit", "-m", "update"]).strip()
    fdl(root, ["push"])
    if publish:
        fdl(root, ["publish"])
    return cid


def _metadata(site: Path, cid: str) -> Path:
    doc = read_json(site / f"rest/{cid}/v1/namespaces/main/tables/t")
    path = uri_to_path(doc["metadata-location"])
    assert path.is_relative_to(site / "catalog/shared")
    return path.parent


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Host, str]:
    monkeypatch.setenv("FDL_SHARE_ICEBERG", "1")
    root = project(tmp_path)
    site = tmp_path / "site"
    local_host(root, file_url(site))
    return root, Host("h", file_url(site), LocalStore(site)), _release(root)


def _replace(root: Path) -> str:
    csv = root.parent / "t.csv"
    csv.write_text("a\n2\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    return _release(root)


@pytest.mark.parametrize("publish", [False, True])
def test_shared_lifetime(package: tuple[Path, Host, str], publish: bool) -> None:
    root, host, first = package
    site = root.parent / "site"
    csv = root.parent / "other.csv"
    csv.write_text("b\n3\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    second = _release(root, publish=publish)
    third = _replace(root)
    old = _metadata(site, first)
    current = _metadata(site, third)
    assert old == _metadata(site, second) and old != current
    sentinel = old / "unrelated"
    sentinel.write_bytes(b"keep")
    files = [old / name for name in ["data.avro", "snap-1.avro", "v1.metadata.json"]]
    expire(host, [Version.parse("1.0.0")], delete=True, resume=False)
    assert all(path.exists() for path in files)
    assert not (site / f"rest/{first}").exists()
    if publish:
        plan = expire(host, [Version.parse("1.1.0")], delete=False, resume=False)
        assert {p.relative_to(site).as_posix() for p in files} <= plan.delete
        expire(host, [Version.parse("1.1.0")], delete=True, resume=False)
        assert all(not path.exists() for path in files)
    assert sentinel.read_bytes() == b"keep"
    assert (current / "data.avro").exists()


def test_shared_resume(package: tuple[Path, Host, str], monkeypatch: pytest.MonkeyPatch) -> None:
    root, host, first = package
    site = root.parent / "site"
    latest = _replace(root)
    old = _metadata(site, first)
    current = _metadata(site, latest)
    target = [Version.parse("1.0.0")]
    leaf = site / f"rest/{latest}/v1/namespaces/main/tables/t"
    original = leaf.read_bytes()
    response = read_json(leaf)
    response["metadata-location"] = (old / "v1.metadata.json").as_uri()
    write_json(leaf, response)
    with pytest.raises(FdlError, match="inconsistent Iceberg REST response"):
        expire(host, target, delete=True, resume=False)
    leaf.write_bytes(original)
    marker = site / f"expiration/{first}.json"
    assert not marker.exists()
    delete = host.store.delete

    def interrupt(key: str) -> None:
        if key.startswith("catalog/shared/") and key.endswith("snap-1.avro"):
            assert marker.exists()
            raise FdlError("interrupted")
        delete(key)

    with monkeypatch.context() as patch:
        patch.setattr(host.store, "delete", interrupt)
        with pytest.raises(FdlError, match="interrupted"):
            expire(host, target, delete=True, resume=False)
    assert (old / "snap-1.avro").exists() and not (old / "data.avro").exists()
    checkpoint = read_json(marker)
    write_json(marker, {**checkpoint, "shared": {"../other": "anything"}})
    with pytest.raises(FdlError, match="invalid shared checkpoint"):
        expire(host, target, delete=True, resume=True)
    write_json(marker, checkpoint)
    delete_dir = host.store.delete_dir

    def interrupt_rest(key: str) -> None:
        delete_dir(key)
        if key == f"rest/{first}/":
            raise FdlError("interrupted REST")

    with monkeypatch.context() as patch:
        patch.setattr(host.store, "delete_dir", interrupt_rest)
        with pytest.raises(FdlError, match="interrupted REST"):
            expire(host, target, delete=True, resume=True)
    assert not (old / "snap-1.avro").exists()
    assert not (site / f"rest/{first}").exists()
    assert (site / f"datapackage-{first}.json").exists()
    expire(host, target, delete=True, resume=True)
    assert not (site / f"datapackage-{first}.json").exists()
    assert (current / "data.avro").exists()


def test_private_leaf_cannot_hide_shared_reference(
    package: tuple[Path, Host, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, host, first = package
    site = root.parent / "site"
    monkeypatch.delenv("FDL_SHARE_ICEBERG")
    latest = _replace(root)
    leaf = site / f"rest/{latest}/v1/namespaces/main/tables/t"
    response = read_json(leaf)
    response["metadata-location"] = (_metadata(site, first) / "v1.metadata.json").as_uri()
    write_json(leaf, response)
    with pytest.raises(FdlError, match="inconsistent Iceberg REST response"):
        expire(host, [Version.parse("1.0.0")], delete=True, resume=False)
    assert (_metadata(site, first) / "data.avro").exists()


def test_named_resource_change_and_offline_reads(
    package: tuple[Path, Host, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from fdl.mirror import mirror
    from test_mirror import scan

    root, host, first = package
    site = root.parent / "site"
    source = root / "datapackage.json"
    spec = read_json(source)
    spec.setdefault("resources", []).append({"name": "notes", "path": "notes.txt"})
    (root / "notes.txt").write_text("extra")
    write_json(source, spec)
    second = _release(root)
    meta = _metadata(site, first)
    assert meta == _metadata(site, second)
    monkeypatch.delenv("FDL_SHARE_ICEBERG")
    leaf = site / f"rest/{second}/v1/namespaces/main/tables/t"
    saved = leaf.read_bytes()
    fdl(root, ["push"])
    assert leaf.read_bytes() == saved
    expire(host, [Version.parse("1.0.0")], delete=True, resume=False)
    resolved = json.loads(fdl(root, ["url"]))
    assert resolved["catalog"] == (site / "rest" / second).as_uri()
    assert read_json(leaf)["metadata-location"] == (meta / "v1.metadata.json").as_uri()
    target = root.parent / "mirror"
    assert mirror(site.as_uri(), target)["commit"] == second
    assert scan(target, second, "main.t") == [(1,)]
    (meta / "snap-1.avro").unlink()
    with pytest.raises(FdlError, match="missing"):
        mirror(site.as_uri(), target)


def test_reject_cross_table_references_before_fetch(package: tuple[Path, Host, str]) -> None:
    from fdl import local

    root, host, cid = package
    site = root.parent / "site"
    key = f"rest/{cid}/v1/namespaces/main/tables/t"
    doc = read_json(site / key)
    desc = read_json(site / f"datapackage-{cid}.json")
    for location in (
        f"https://other/catalog/shared/{cid}/main.t",
        f"{host.url}catalog/shared/{cid}/main.other",
        f"{host.url}catalog/shared/A{cid[1:]}/main.t",
        f"{host.url}catalog/shared/../main.t",
        f"{host.url}catalog/shared/{cid}/main.t?test",
        f"{host.url}catalog/{cid[:-1]}{'1' if cid[-1] == '0' else '0'}/main.t",
    ):
        doc["metadata"]["location"] = location
        doc["metadata-location"] = f"{location}/metadata/v1.metadata.json"

        def fetch(path: str) -> bytes:
            assert path == key
            return json.dumps(doc).encode()

        with pytest.raises(FdlError, match="invalid table location"):
            local.load(host.url, desc, fetch)


def test_prefetch_still_checks_remote_descriptor(
    package: tuple[Path, Host, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from fdl import versions
    from fdl.project import Project

    root, host, cid = package
    monkeypatch.setattr(LocalStore, "is_s3", property(lambda self: True))
    listed = versions.Listed.latest(versions.version_list(host))
    project = Project.open(root)
    assert listed.manifest(host, project=project).tables == listed.manifest(host).tables
    descriptor = root.parent / "site" / f"datapackage-{cid}.json"
    descriptor.write_bytes(descriptor.read_bytes() + b" ")
    with pytest.raises(FdlError, match="SHA-256 mismatch"):
        listed.manifest(host, project=project)
    descriptor.unlink()
    with pytest.raises(FdlError, match="missing published manifest"):
        listed.manifest(host, project=project)


def test_publish_requires_valid_leaf(package: tuple[Path, Host, str]) -> None:
    from test_lifecycle_full import run

    root, _, first = package
    csv = root.parent / "other.csv"
    csv.write_text("b\n3\n", encoding="utf-8")
    fdl(root, ["table", "add", str(csv)])
    second = _release(root, publish=False)
    site = root.parent / "site"
    leaf = site / f"rest/{second}/v1/namespaces/main/tables/t"
    content = read_json(leaf)
    content["metadata-location"] = "https://other/metadata.json"
    write_json(leaf, content)
    out = run(root, ["publish", second])
    assert out.returncode and "inconsistent Iceberg REST response" in out.stderr
    assert read_json(site / "datapackage.json")["resources"][0]["fdl:commit"] == first
    assert not (site / "rest/v1").exists()


def test_exclusions() -> None:
    from fdl import manifest, shared

    res = {"schema": {"fields": []}}
    file = manifest.DataFile(manifest.StoredFile("tables/t.parquet"))
    assert not shared.eligible(res, [file])
    file.file.hash = "sha256:" + "a" * 64
    assert shared.eligible(res, [file])
    file.vector = b"vector"
    assert not shared.eligible(res, [file])
    file.vector = None
    file.deletes = manifest.DataFile(manifest.StoredFile("tables/d.parquet"))
    assert not shared.eligible(res, [file])
    assert not shared.eligible({"schema": {"fields": [{"fdl:type": "geometry"}]}}, [])


def test_lost_binding_does_not_recreate_a_private_table(package: tuple[Path, Host, str]) -> None:
    from test_lifecycle_full import run

    root, _, cid = package
    site = root.parent / "site"
    (site / f"rest/{cid}/v1/namespaces/main/tables/t").unlink()
    out = run(root, ["push"])
    assert out.returncode and "missing original REST binding" in out.stderr
    assert not (site / "catalog" / cid).exists()
