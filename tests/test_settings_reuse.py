"""A repeated host lookup must notice new settings even with unchanged file metadata."""

import os

import pytest

from fdl import ducklake, host, project
from fdl.disk import write_json
from fdl.errors import FdlError


def test_settings_validation_tracks_values_per_project(tmp_path, monkeypatch):
    project.init_project(tmp_path, "demo")
    path = tmp_path / project.SETTINGS
    config = {
        "hosts": {"default": {"url": "https://example.org/", "store": "s3://bucket/data"}},
        "ducklake": {"catalog": "catalog.db"},
    }
    write_json(path, config)
    original = path.stat()
    validated = []
    validate = project._validate_settings

    def count(value):
        validated.append(value)
        validate(value)

    monkeypatch.setattr(project, "_validate_settings", count)
    # Do not load any credentials or make network requests.
    monkeypatch.setattr(host.Store, "open", lambda *args, **kwargs: object())
    checkout = project.Project(tmp_path)
    assert host.open_host(checkout).url == "https://example.org/"
    assert ducklake.catalog(checkout).path == tmp_path / "catalog.db"
    checkout.settings()["hosts"]["default"]["url"] = "https://mutated.example.org/"
    assert host.open_host(checkout).url == "https://example.org/"
    assert len(validated) == 1

    assert project.Project(tmp_path).settings() == config
    assert len(validated) == 2
    path.write_bytes(path.read_bytes().replace(b"https://", b"wrong://"))
    os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert path.stat().st_size == original.st_size
    for _ in range(2):
        with pytest.raises(FdlError, match="URL must start"):
            host.open_host(checkout)
    assert len(validated) == 4
    path.unlink()
    assert checkout.settings() == {}
