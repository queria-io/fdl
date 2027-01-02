"""External commands use the working DuckLake and the project's own pins."""
import json
from pathlib import Path
import sys

from test_lifecycle_full import fdl, read_json, run, write_json

PYTHON = ["run", "--", sys.executable, "-c"]


def test_build_environment_and_argv(tmp_path: Path) -> None:
    root = tmp_path / "project with spaces"
    fdl(root, ["init", "--name", "test"])
    child = """import json, os, sys
assert "FDL_DEP_OTHER" not in os.environ
assert os.environ["FDL_DEP_OTHER_TOKEN"] == "sentinel"
print(json.dumps([os.getcwd(), os.environ["FDL_WORKING"], os.environ["FDL_DATA_PATH"], sys.argv[1:]]))
"""
    args = ["-C", "elsewhere", "--dir=other", "literal $HOME ; *"]
    for catalog in [".fdl/metadata.db", ".fdl/work.sqlite"]:
        if catalog.endswith("sqlite"):
            fdl(root, ["config", "ducklake", catalog, "--path", "tables/"])
            write_json(root / "fdl-lock.json", {"lockfileVersion": 2})
        result = fdl(root, [*PYTHON, child, *args], env_extra={
            "FDL_WORKING": "stale", "FDL_DATA_PATH": "stale",
            "FDL_DEP_OTHER": "stale", "FDL_DEP_OTHER_TOKEN": "sentinel",
        })
        cwd, working, data, argv = json.loads(result)
        assert Path(cwd) == root.resolve()
        assert working == (root.resolve() / catalog).as_posix()
        assert data == (root.resolve() / "tables").as_posix() + "/"
        assert Path(data).is_dir() and Path(working).parent.is_dir()
        assert argv == args


def test_locked_inputs_are_offline_and_required(tmp_path: Path) -> None:
    shop, site, root = (tmp_path / name for name in ("shop", "site", "consumer"))
    fdl(shop, ["init", "--name", "shop"])
    (shop / "model.sql").write_text("SELECT 1", encoding="utf8")
    doc = read_json(shop / "datapackage.json")
    doc["resources"] = [{"name": "model", "path": "model.sql"}]
    write_json(shop / "datapackage.json", doc)
    fdl(shop, ["host", "add", "../site"])
    fdl(shop, ["publish"])
    fdl(root, ["init", "--name", "consumer"])
    fdl(root, ["install", site.resolve().as_uri(), "--name", "my_shop", "--version", "^1.0.0"])
    lock = root / "fdl-lock.json"
    pin = read_json(lock)["dependencies"]["my_shop"]
    site.rename(tmp_path / "offline")
    child = """import os
for suffix in ("", "_VERSION", "_MANIFEST"):
    print(os.environ["FDL_DEP_MY_SHOP" + suffix])
"""
    assert fdl(root, [*PYTHON, child]).splitlines() == [
        pin["url"] + "rest/" + pin["commit"],
        pin["version"],
        pin["url"] + "datapackage-" + pin["commit"] + ".json",
    ]
    lock.unlink()
    assert run(root, [*PYTHON, "open('started','w').close()"]).returncode != 0
    assert not (root / "started").exists()


def test_run_errors(tmp_path: Path) -> None:
    fdl(tmp_path, ["init", "--name", "test"])
    assert run(tmp_path, [*PYTHON, "raise SystemExit(37)"]).returncode == 37
    for args in [["run"], ["run", "--"], ["run", "python"], ["run", "--", "fdl-no-such-program"]]:
        error = run(tmp_path, args)
        assert error.returncode != 0 and "Traceback" not in error.stderr


def test_child_table_is_committable(tmp_path: Path) -> None:
    fdl(tmp_path, ["init", "--name", "test"])
    fdl(tmp_path, [*PYTHON, """import duckdb, os
db = duckdb.connect()
db.execute("LOAD ducklake")
path = os.environ["FDL_WORKING"].replace("'", "''")
data = os.environ["FDL_DATA_PATH"].replace("'", "''")
db.execute(f"ATTACH 'ducklake:{path}' AS lake (DATA_PATH '{data}', DATA_INLINING_ROW_LIMIT 0)")
db.execute("CREATE TABLE lake.main.items AS SELECT 42 AS id")
db.execute("DETACH lake")
"""])
    fdl(tmp_path, ["commit", "-m", "built"])
    manifest, = (tmp_path / ".fdl/commits").glob("*/datapackage.json")
    assert read_json(manifest)["resources"][0]["name"] == "main.items"
