"""Files on a host that the current version of the command does not write."""

import hashlib
import json
from pathlib import Path


def catalog_only(site: Path, commit: str) -> None:
    """Make the published manifest one that has no list of files."""
    path = site / f"datapackage-{commit}.json"
    doc = _read(path)
    for resource in doc["resources"]:
        resource.pop("path" if resource.get("type") == "table" else "", None)
        resource.pop("fdl:files", None)
    _write(path, doc)
    digest = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    index = site / "datapackage.json"
    listed = _read(index)
    entry = next(r for r in listed["resources"] if r["fdl:commit"] == commit)
    entry["hash"] = digest
    _write(index, listed)
    record = site / "releases" / f"{entry['fdl:version']}.json"
    release = _read(record)
    release["hash"] = digest
    _write(record, release)


def _read(path: Path) -> dict:
    return json.loads(path.read_bytes())


def _write(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")
