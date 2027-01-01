"""Project configuration is a checkout-local input, never a package field."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from fdl import project
from fdl.disk import read_object, write_json
from fdl.errors import FdlError


def run(root: Path, *args: str, fails: bool = False) -> str:
    proc = subprocess.run(
        [str(Path(sys.executable).with_name("fdl")), *args],
        cwd=root, env=dict(os.environ, FDL_AUTHOR_NAME="Test"), text=True,
        capture_output=True, timeout=60,
    )
    assert (proc.returncode != 0) == fails, (args, proc.stdout, proc.stderr)
    return proc.stderr if fails else proc.stdout


def test_settings_follow_checkout_not_package(tmp_path: Path) -> None:
    run(tmp_path, "init", "--name", "shop")
    package = tmp_path / project.SOURCE
    clean = package.read_bytes()
    assert not (tmp_path / project.SETTINGS).exists()
    run(tmp_path, "host", "add", "site", "--name", "local")
    run(tmp_path, "host", "add", "other", "--name", "other")
    run(tmp_path, "config", "ducklake", "catalog.db", "--path", "warehouse/")
    cfg = json.loads(run(tmp_path, "config", "show"))
    assert cfg["ducklake"] == {"catalog": "catalog.db", "path": "warehouse/"}
    assert set(cfg["hosts"]) == {"local", "other"}
    run(tmp_path, "config", "unset", "ducklake")
    run(tmp_path, "host", "remove", "other")
    assert package.read_bytes() == clean
    assert not (tmp_path / "fdl.toml").exists()
    assert run(tmp_path, "host", "list").splitlines() == ["local\thttp://localhost:8000/\tsite"]
    (tmp_path / "sales.csv").write_text("id,amount\n1,15\n")
    run(tmp_path, "table", "add", "sales.csv")
    assert "as 0.1.0" in run(tmp_path, "publish", "--minor")
    assert package.read_bytes() == clean
    run(tmp_path, "host", "add", "preview", "--name", "preview")
    assert run(tmp_path, "commit").strip() == "nothing to commit"
    run(tmp_path, "host", "remove", "local")
    assert (tmp_path / "site" / project.SOURCE).exists()


def test_obsolete_settings_are_rejected(tmp_path: Path) -> None:
    project.init_project(tmp_path, "shop")
    source = tmp_path / project.SOURCE
    original = read_object(source)
    for key in project.LEGACY_KEYS:
        write_json(source, {**original, key: {}})
        with pytest.raises(FdlError, match=key):
            project.Project(tmp_path).source()
    for command in ("dbt", "listing", "migrate"):
        assert command in run(tmp_path, "config", command, fails=True)
    write_json(source, {"name": "shop"})
    with pytest.raises(FdlError, match="/id"):
        project.Project(tmp_path).source()
    for identity in (None, "invalid", 123):
        write_json(source, {**original, "id": identity})
        with pytest.raises(FdlError, match="/id"):
            project.Project(tmp_path).source()


@pytest.mark.parametrize("bad", [
    {"listing": {"hideUndescribed": True}},
    {"dbt": {"manifest": "target/manifest.json"}},
    {"dbt": {"manifest": "target/manifest.json", "sql": "false"}},
    {"ducklake": {"catalog": "metadata.db", "path": "../"}},
    {"hosts": {"site": {"store": "out", "url": "https://user:secret@example.org/"}}},
    {"hosts": {"site": {"url": "https://example.org/"}}},
    {"token": "secret"},
])
def test_invalid_settings_are_rejected_before_writing(tmp_path: Path, bad: dict) -> None:
    project.init_project(tmp_path, "shop")
    with pytest.raises(FdlError) as exc:
        project.Project(tmp_path).write_settings(bad)
    assert "secret" not in str(exc.value)
    assert not (tmp_path / project.SETTINGS).exists()


def test_legacy_manifest_unifies_root_pins() -> None:
    from fdl.manifest import MANIFEST_SCHEMA, normalize_manifest

    pin = {"name": "terms", "id": "old-id", "version": "1.0.0", "commit": "old-commit"}
    legacy = {"$schema": MANIFEST_SCHEMA, "fdl:dependencies": [dict(pin)],
              "fdl:definitions": [{**pin, "entities": ["jp.city"]}],
              "resources": [{}]}
    converted = normalize_manifest(legacy)
    assert converted["dependencies"] == [pin]
    assert "fdl:definitions" not in converted and "fdl:dependencies" not in converted
