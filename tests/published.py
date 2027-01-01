"""Files on a host that the current version of the command does not write."""

import hashlib
import json
from pathlib import Path

from fdl import local, manifest
from fdl.project import Project


def legacy_publication(root: Path, site: Path, commit: str, *, direct: bool) -> None:
    """Reproduce the two pre-cutover encodings and local direct-read markers."""
    path = site / f"datapackage-{commit}.json"
    snapshot = local.open_commit(Project.open(root), commit)
    # Older descriptors embedded the physical schema and the working catalog.
    doc = snapshot.descriptor
    for table in manifest.tables(doc):
        name = table["name"]
        files = manifest.scan(snapshot.tables, name)
        if direct:
            (root / ".fdl" / "commits" / commit / "catalog" / name / "direct").touch()
            table["path"] = [f.file.path for f in files]
        table["fdl:files"] = [f.to_dict() for f in files]
    path.write_bytes(json.dumps(doc, indent=2, ensure_ascii=False).encode())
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
