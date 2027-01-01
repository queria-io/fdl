"""Only reuse imported Parquet metrics after verifying the bytes and schema."""

from copy import deepcopy
import os

from fdl import bounds, cli, commit
from fdl.project import Project


def test_reuse_checks_bytes_and_fields(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FDL_AUTHOR_NAME", "Test")
    cli.main(["init", "--name", "demo"])
    project = Project(tmp_path)
    project.write_source({**project.source(), "licenses": ["CC0-1.0"]})
    (tmp_path / "items.csv").write_text("id,value\n1,aa\n2,bb\n")
    cli.main(["table", "add", "items.csv"])
    cli.main(["commit", "-m", "initial"])
    parent = project.head()
    snapshot = project.commit_manifest(parent)
    resources = project.source()["resources"]
    name = resources[0]["name"]
    path = tmp_path / resources[0]["path"][0]

    def reuse():
        return commit._verified_imports(project, parent, snapshot, resources, {})

    assert reuse()[name] == snapshot.tables[name]
    assert not commit._verified_imports(project, parent, snapshot, resources, {name: []})
    fields = resources[0]["schema"]["fields"]
    before = deepcopy(fields)
    fields[0]["fdl:id"] += 100
    assert not reuse()
    fields[:] = before
    assert reuse()

    calls = []
    original = bounds.metadata

    def counted(*args, **kwargs):
        calls.append(args[0])
        return original(*args, **kwargs)

    monkeypatch.setattr(bounds, "metadata", counted)
    cli.main(["commit", "-m", "unchanged"])
    assert project.head() == parent
    (tmp_path / "items.fdl.yml").write_text("table: main.items\ndescription: Items\n")
    cli.main(["commit", "-m", "describe"])
    assert project.head() != parent
    assert project.commit_manifest(project.head()).tables == snapshot.tables
    assert not calls

    # A digest in the file name or matching size and mtime cannot prove identity.
    stat = path.stat()
    body = bytearray(path.read_bytes())
    body[8] ^= 1
    path.write_bytes(body)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert not reuse()
    path.unlink()
    assert not reuse()
