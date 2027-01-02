"""A consumer may keep a 0.55 pin while its registry adds a new major."""

from pathlib import Path
import sys

import pytest

from fdl import upstream
from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.manifest import CATALOG_SCHEMA, LOCK_SCHEMA
from fdl.project import Project
from fdl.uuidv7 import now_v7
from test_lifecycle_full import fdl, file_url, read_json, write_json


@pytest.mark.parametrize("early", [True, False])
def test_import_pinned_input(tmp_path: Path, early: bool) -> None:
    root, site = tmp_path / "consumer", tmp_path / "calendar"
    site.mkdir()
    fdl(root, ["init", "--name", "consumer"])
    source, lock = root / "datapackage.json", root / "fdl-lock.json"
    url, identity, commit = file_url(site), str(now_v7()), str(now_v7())
    path = f"commits/{commit}.json" if early else f"datapackage-{commit}.json"
    (site / path).parent.mkdir(exist_ok=True)
    write_json(site / path, {
        "fdl:id" if early else "id": identity, "name": "calendar", "fdl:commit": commit,
        "resources": [{"type": "table", "name": "terms.day", "fdl:files": []}],
    })
    digest = "sha256:" + sha256_bytes((site / path).read_bytes())
    rest = site / f"rest/{commit}/v1"
    rest.mkdir(parents=True)
    write_json(rest / "config", {})
    pin = {
        "url": url, "id": identity, "requested": "=1.2.1", "version": "1.2.1",
        "commit": commit, "path": path, "catalog": url + f"rest/{commit}", "hash": digest,
    }
    requested = {"url": url.rstrip("/") if early else url, "version": pin["requested"]}
    write_json(source, {**read_json(source), "fdl:dependencies": {
        "calendar": requested,
    }})
    write_json(lock, {"$schema": LOCK_SCHEMA, "lockfileVersion": 1, "dependencies": {"calendar": pin}})
    before = source.read_bytes(), lock.read_bytes()
    index = {
        "name": "calendar", "resources": [{
            "name": "1.2.1", "fdl:version": "1.2.1", "fdl:commit": commit,
            "hash": digest, "path": path, "fdl:catalog": f"catalog/{commit}/",
        }],
    }
    write_json(site / "datapackage.json", index)
    fdl(root, ["install", "--frozen"])
    drift = read_json(source)
    drift["fdl:dependencies"]["calendar"]["url"] = url + "different/"
    write_json(source, drift)
    with pytest.raises(FdlError, match="out of date"):
        upstream.lock(Project.open(root), verify=True)
    source.write_bytes(before[0])
    index.update({"id": identity, "$schema": CATALOG_SCHEMA, "profile": "data-package-catalog"})
    for version in ("2.0.0", "2.0.1"):
        new = str(now_v7())
        index["resources"].append({
            "name": version, "fdl:commit": new, "path": f"datapackage-{new}.json",
            "hash": "sha256:" + "0" * 64,
        })
        write_json(site / "datapackage.json", index)
        fdl(root, ["install", "--frozen"])
    fdl(root, ["install"])
    fdl(root, ["install", url, "--name", "calendar"])
    read_path = "import os; print(os.environ['FDL_DEP_CALENDAR_MANIFEST'])"
    assert fdl(root, ["run", "--", sys.executable, "-c", read_path]).strip() == url + path
    assert before == (source.read_bytes(), lock.read_bytes())
    for field, invalid in (("catalog", url + "rest/other"), ("path", "../danger")):
        broken = read_json(lock)
        broken["dependencies"]["calendar"][field] = invalid
        write_json(lock, broken)
        with pytest.raises(FdlError, match="invalid locked"):
            upstream.lock(Project.open(root), verify=True)
        lock.write_bytes(before[1])
    alternate = f"datapackage-{commit}.json" if early else f"commits/{commit}.json"
    broken = read_json(lock)
    broken["dependencies"]["calendar"]["path"] = alternate
    write_json(lock, broken)
    with pytest.raises(FdlError, match="locked path"):
        upstream.lock(Project.open(root), verify=True)
    lock.write_bytes(before[1])
    fdl(root, ["update"])
    assert "fdl:dependencies" not in read_json(source)
    assert read_json(lock)["lockfileVersion"] == 2
    assert read_json(lock)["dependencies"]["calendar"] == {
        **{k: pin[k] for k in ("url", "id", "version", "commit", "hash")},
        "requested": requested,
    }
    fdl(root, ["install", "--frozen"])
