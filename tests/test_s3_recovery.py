"""Recover a lost publication response and interrupted S3 cleanup offline."""

from moto import mock_aws
import pytest

from fdl import connect, expire, publish, push, restore, versions
from fdl.authorship import Authorship
from fdl.errors import FdlError
from fdl.host import Host
from fdl.project import Project
from fdl.store import S3Store
from test_lifecycle_full import fdl, project


@mock_aws
def test_lost_index_response_and_interrupted_expiration(tmp_path, monkeypatch):
    root = project(tmp_path)
    writer = Project(root)
    store = S3Store(bucket="fdl-test", prefix="ds", region="us-east-1", endpoint=None,
                    access_key_id="test", secret_access_key="test", retries=0)
    store.client.create_bucket(Bucket="fdl-test")
    host = Host("site", "https://example.org/ds/", store)

    first = fdl(root, ["commit"]).strip()
    push.push(writer, host, first)
    publish.publish(writer, host, first)
    csv = tmp_path / "t.csv"
    csv.write_text("a\n2\n")
    fdl(root, ["add", "--replace", str(csv)])
    second = fdl(root, ["commit"]).strip()
    push.push(writer, host, second)

    replace = store.replace

    def lost_response(key, data, etag):
        result = replace(key, data, etag)
        if key == "datapackage.json":
            assert result
            raise FdlError("lost PUT response")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(store, "replace", lost_response)
        with pytest.raises(FdlError, match="lost PUT response"):
            publish.publish(writer, host, second)

    original, latest = versions.version_list(host)
    index = store.read("datapackage.json").bytes
    assert publish.publish(writer, host, second) == latest.number
    assert store.read("datapackage.json").bytes == index
    # The restored commit has been pushed but is not yet in the version list.
    # Both its data and the still-published second release must survive cleanup.
    pinned = {}
    for entry in (original, latest):
        key = entry.manifest(host).tables["main.t"][0].file.path
        pinned[key] = store.read(key).bytes
    assert len(pinned) == 2
    restored = restore.restore(
        writer, host, str(original.number), False, Authorship("Tester", message="restore first")
    )
    push.push(writer, host, restored)

    delete_dir = store.delete_dir

    def interrupted(key):
        delete_dir(key)
        if key.startswith("catalog/"):
            raise FdlError("interrupted after removing catalog")

    with monkeypatch.context() as patch:
        patch.setattr(store, "delete_dir", interrupted)
        with pytest.raises(FdlError, match="interrupted after removing catalog"):
            expire.expire(host, [original.number], True, False)

    expire.expire(host, [original.number], True, True)
    assert store.read(original.path) is None
    assert not store.list(f"rest/{first}/")
    assert publish.publish(writer, host, second) == latest.number
    assert {key: store.read(key).bytes for key in pinned} == pinned
    publish.publish(writer, host, restored)
    (root / "edit.sql").write_text("INSERT INTO main.t VALUES (3)")
    fdl(root, ["sql", "edit.sql"])
    with connect(root) as db:
        assert db.execute("SELECT a FROM main.t ORDER BY a").fetchall() == [(1,), (3,)]
    edited = fdl(root, ["commit"]).strip()
    push.push(writer, host, edited)
    publish.publish(writer, host, edited)
    entries = versions.version_list(host)
    assert [v.commit for v in entries if v.is_active()] == [second, restored, edited]
