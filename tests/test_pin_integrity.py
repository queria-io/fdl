"""A version remains immutable even when a static host is replaced."""

from pathlib import Path

import pytest

from fdl import http_auth, upstream
from fdl.disk import read_object, write_json
from fdl.errors import FdlError
from fdl.project import Project, init_project
from test_upstream_and_read import _make_published_site


def snapshot(project: Project) -> tuple[bytes, bytes]:
    return ((project.root / "datapackage.json").read_bytes(), (project.root / "fdl-lock.json").read_bytes())


@pytest.fixture
def consumer(tmp_path: Path) -> Project:
    init_project(tmp_path / "report", "report")
    return Project.open(tmp_path / "report")


@pytest.mark.parametrize("operation", ["update", "lock", "add", "alias"])
@pytest.mark.parametrize("same_commit", [True, False])
def test_replaced_release(consumer, tmp_path, operation, same_commit):
    site = tmp_path / "input"
    identity, versions = _make_published_site(site)
    upstream.dep_add(consumer, "orders", site.as_uri())
    changed = {"version": "1.0.0", "tables": []}
    if same_commit:
        changed["commit"] = versions[0]["fdl:commit"]
    _make_published_site(site, ds_id=identity, version_specs=[changed])
    if operation == "lock":
        source = consumer.source()
        source["dependencies"]["orders"]["version"] = "1.0.0"
        consumer.write_source(source)
    before = snapshot(consumer)
    with pytest.raises(FdlError, match="locked commit or manifest hash changed"):
        if operation == "update":
            upstream.update(consumer)
        elif operation == "lock":
            upstream.lock(consumer)
        else:
            upstream.dep_add(consumer, "other" if operation == "alias" else "orders", site.as_uri())
    assert snapshot(consumer) == before


@pytest.mark.parametrize("operation", ["add", "update", "lock"])
def test_downgrade_needs_exact_version(consumer, tmp_path, operation):
    site = tmp_path / "input"
    _make_published_site(site, version_specs=[{"version": "1.0.0"}, {"version": "1.1.0"}])
    upstream.dep_add(consumer, "orders", site.as_uri(), "^1.0.0")
    path = site / "datapackage.json"
    index = read_object(path)
    index["resources"] = [r for r in index["resources"] if r["name"] == "1.0.0"]
    write_json(path, index)
    if operation == "lock":
        source = consumer.source()
        source["dependencies"]["orders"]["version"] = "*"
        consumer.write_source(source)
    before = snapshot(consumer)
    with pytest.raises(FdlError, match="refusing downgrade"):
        if operation == "add":
            upstream.dep_add(consumer, "orders", site.as_uri())
        elif operation == "lock":
            upstream.lock(consumer)
        else:
            upstream.update(consumer)
    assert snapshot(consumer) == before
    upstream.dep_add(consumer, "orders", site.as_uri(), "1.0.0")
    assert upstream.checked_lock(consumer)["dependencies"]["orders"]["version"] == "1.0.0"


@pytest.mark.parametrize("change", ["missing", "extra", "stale"])
def test_targeted_update_preflight(consumer, tmp_path, monkeypatch, change):
    site = tmp_path / "input"
    _make_published_site(site)
    for name in ("alpha", "beta"):
        upstream.dep_add(consumer, name, site.as_uri())
    source = consumer.source()
    deps = source["dependencies"]
    if change == "missing":
        deps["third"] = deps["beta"]
    elif change == "extra":
        del deps["beta"]
    else:
        deps["beta"]["version"] = "*"
    consumer.write_source(source)
    before = snapshot(consumer)
    monkeypatch.setattr(http_auth, "fetch", lambda *_: pytest.fail("unexpected network read"))
    with pytest.raises(FdlError, match="fdl install"):
        upstream.update(consumer, ["alpha"])
    assert snapshot(consumer) == before


def test_saved_short_names_never_use_registry(consumer, tmp_path, monkeypatch):
    site = tmp_path / "input"
    _make_published_site(site)
    upstream.dep_add(consumer, "sales", site.as_uri())
    monkeypatch.setattr(http_auth, "fetch", lambda *_: pytest.fail("unexpected network read"))
    original = consumer.source()
    consumer.write_source({**original, "dependencies": {"sales": "private/sales@1.0.0"}})
    with pytest.raises(FdlError, match="fdl install"):
        upstream.update(consumer)
    consumer.write_source(original)
    path = consumer.root / "fdl-lock.json"
    lock = read_object(path)
    lock["dependencies"]["sales"]["requested"] = "private/sales@1.0.0"
    write_json(path, lock)
    with pytest.raises(FdlError, match="requested"):
        upstream.lock(consumer, verify=True)
