"""Project configuration is a checkout-local input, never a package field."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from jsonschema import Draft202012Validator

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
    run(tmp_path, "config", "dbt", "target/manifest.json", "--sql", "--import-constraints")
    cfg = json.loads(run(tmp_path, "config", "show"))
    assert cfg["dbt"] == {"manifest": "target/manifest.json", "sql": True, "import_constraints": True}
    assert cfg["ducklake"] == {"catalog": "catalog.db", "path": "warehouse/"}
    assert set(cfg["hosts"]) == {"local", "other"}
    run(tmp_path, "config", "dbt", "build/manifest.json")
    assert json.loads(run(tmp_path, "config", "show"))["dbt"] == {"manifest": "build/manifest.json"}
    run(tmp_path, "config", "unset", "ducklake")
    run(tmp_path, "config", "unset", "dbt")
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


def test_migration_preserves_declarations_and_refuses_conflicts(tmp_path: Path) -> None:
    project.init_project(tmp_path, "shop")
    source = tmp_path / project.SOURCE
    original = read_object(source)
    original["dependencies"] = {"dates": "queria/calendar@^1.2.1"}
    old = {
        "fdl:publish": {"site": {"store": "out", "url": "https://example.org/shop/"}},
        "fdl:ducklake": {"catalog": "metadata.db", "path": "tables/"},
        "fdl:dbt": {"manifest": "target/manifest.json", "sql": True},
    }
    schema = read_object(Path(project.__file__).parent / "schemas/v2/dataset.json")
    for key, value in old.items():
        assert not Draft202012Validator(schema).is_valid({**original, key: value})
    write_json(source, {**original, **old})
    locked = tmp_path / "fdl-lock.json"
    locked.write_text("{}")
    assert "config migrate" in run(tmp_path, "host", "list", fails=True)
    assert "config migrate" in run(tmp_path, "publish", fails=True)
    assert "migrated" in run(tmp_path, "config", "migrate")
    assert read_object(source) == original
    settings = tmp_path / project.SETTINGS
    assert read_object(settings) == {project.LEGACY_SETTINGS[k]: v for k, v in old.items()}
    assert "nothing to migrate" in run(tmp_path, "config", "migrate")
    write_json(source, {**original, **old, "fdl:dbt": {"manifest": "different.json"}})
    saved = source.read_bytes(), settings.read_bytes()
    assert "conflicting dbt" in run(tmp_path, "config", "migrate", fails=True)
    assert saved == (source.read_bytes(), settings.read_bytes())
    assert locked.read_text() == "{}"


@pytest.mark.parametrize("bad", [
    {"dbt": {"manifest": "../secret.json"}},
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


def test_migrate_identity_and_listing(tmp_path: Path) -> None:
    project.init_project(tmp_path, "shop")
    proj = project.Project(tmp_path)
    package = proj.source()
    legacy = dict(package)
    legacy["fdl:id"] = legacy.pop("id")
    legacy["$schema"] = project.OLD_DATASET_SCHEMA
    legacy["fdl:undescribed"] = "hidden"
    proj.write_source(legacy)
    assert "config migrate" in run(tmp_path, "check", fails=True)
    run(tmp_path, "config", "migrate")
    assert proj.source() == package
    assert proj.settings() == {"listing": {"hideUndescribed": True}}
    assert not proj.migrate_settings()
    run(tmp_path, "config", "unset", "listing")
    assert proj.settings() == {}
    run(tmp_path, "config", "listing", "--hide-undescribed")
    assert proj.source() == package
    assert proj.settings()["listing"]["hideUndescribed"] is True


def test_migrate_id_only_and_conflicts(tmp_path: Path) -> None:
    project.init_project(tmp_path, "shop")
    proj = project.Project(tmp_path)
    original = proj.source()
    legacy = dict(original)
    legacy["fdl:id"] = legacy.pop("id")
    proj.write_source(legacy)
    assert proj.migrate_settings()
    assert proj.source() == original
    assert not (tmp_path / project.SETTINGS).exists()
    proj.write_settings({"listing": {"hideUndescribed": False}})
    for changes in (
        {"id": "00000000-0000-0000-0000-000000000000"},
        {"fdl:id": "invalid"},
        {"fdl:undescribed": "visible"},
        {"fdl:undescribed": "hidden"},
    ):
        proj.write_source({**legacy, **changes})
        saved = [(tmp_path / f).read_bytes() for f in (project.SOURCE, project.SETTINGS)]
        with pytest.raises(FdlError):
            proj.migrate_settings()
        assert saved == [(tmp_path / f).read_bytes() for f in (project.SOURCE, project.SETTINGS)]


def test_merge_dependencies_without_network_or_repinning(tmp_path: Path) -> None:
    project.init_project(tmp_path, "shop")
    proj = project.Project(tmp_path)
    dep = {"url": "https://example.org/vocab/", "version": "^1.0.0"}
    pin = dict(url=dep["url"], requested=dep, version="1.0.0", id=proj.source()["id"],
               commit="019b57a1-0000-7000-8000-000000000001", hash="sha256:" + "a" * 64)
    source = {**proj.source(), "fdl:dependencies": {"both": dep}, "fdl:definitions": {"both": dep, "terms": dep}}
    lock = {"lockfileVersion": 2, "dependencies": {"both": pin},
            "definitions": {name: {**pin, "entities": ["jp.city"]} for name in ("both", "terms")}}
    path = tmp_path / project.LOCKFILE
    write_json(path, lock)
    proj.write_source(source)
    assert "config migrate" in run(tmp_path, "lock", fails=True)
    assert proj.migrate_settings()
    assert proj.source()["dependencies"] == {"both": dep, "terms": dep}
    assert read_object(path) == {"lockfileVersion": 2, "dependencies": {"both": pin, "terms": pin}}
    assert not proj.migrate_settings()
    assert "FDL_DEP_TERMS_VERSION" in run(tmp_path, "env")
    proj.write_source(source)
    lock["definitions"]["both"]["version"] = "1.0.1"
    write_json(path, lock)
    with pytest.raises(FdlError, match="conflicting dependency"):
        proj.migrate_settings()
    assert read_object(path) == lock
    assert read_object(tmp_path / project.SOURCE) == source


def test_legacy_manifest_unifies_root_pins_and_table_lineage() -> None:
    from fdl.manifest import MANIFEST_SCHEMA, normalize_manifest

    pin = {"name": "terms", "id": "old-id", "version": "1.0.0", "commit": "old-commit"}
    legacy = {"$schema": MANIFEST_SCHEMA, "fdl:dependencies": [dict(pin)],
              "fdl:definitions": [{**pin, "entities": ["jp.city"]}],
              "resources": [{"fdl:dependencies": ["terms.main.city"]}]}
    converted = normalize_manifest(legacy)
    assert converted["dependencies"] == [pin]
    assert converted["resources"][0]["dependencies"] == ["terms.main.city"]
    assert "fdl:definitions" not in converted and "fdl:dependencies" not in converted
