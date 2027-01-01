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


def test_trust_stat_requires_a_stable_hash_and_explicit_opt_in(tmp_path, monkeypatch):
    import pytest
    if os.name != "posix":
        pytest.skip("file identity reuse requires POSIX change times")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FDL_AUTHOR_NAME", "Test")
    monkeypatch.setenv("FDL_TRUST_FILE_STAT", "1")
    cli.main(["init", "--name", "demo"])
    project = Project(tmp_path)
    project.write_source({**project.source(), "licenses": ["CC0-1.0"]})
    (tmp_path / "items.csv").write_text("id,value\n1,aa\n2,bb\n")
    cli.main(["table", "add", "items.csv"])
    cli.main(["commit", "-m", "initial"])
    parent = project.head()
    resources = project.source()["resources"]
    path = tmp_path / resources[0]["path"][0]
    cache = tmp_path / ".fdl/file-stat.json"
    calls = []
    original = commit.sha256_file

    def counted(file):
        calls.append(file.resolve())
        return original(file)

    monkeypatch.setattr(commit, "sha256_file", counted)
    cli.main(["commit", "-m", "same"])
    assert not calls
    monkeypatch.delenv("FDL_TRUST_FILE_STAT")
    cli.main(["commit", "-m", "default"])
    assert calls == [path]
    monkeypatch.setenv("FDL_TRUST_FILE_STAT", "1")
    cache.write_text("{")
    cli.main(["commit", "-m", "invalid cache"])
    assert calls == [path] * 2
    cli.main(["commit", "-m", "warm"])
    assert calls == [path] * 2
    replaced = path.with_suffix(".new")
    replaced.write_bytes(path.read_bytes())
    replaced.replace(path)
    cli.main(["commit", "-m", "replaced"])
    assert calls == [path] * 3
    assert parent == project.head()

    old = path.stat()
    data = bytearray(path.read_bytes())
    data[9] ^= 1
    path.write_bytes(data)
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
    assert not commit._verified_imports(project, parent, project.commit_manifest(parent), resources, {})
    assert calls == [path] * 4


def test_stat_ignores_links_and_changes_during_hash(tmp_path, monkeypatch):
    from fdl.file_stat import Observations
    monkeypatch.setenv("FDL_TRUST_FILE_STAT", "1")
    seen = Observations(tmp_path)
    path = tmp_path / "data"
    path.write_bytes(b"a")
    before = seen.stamp(path)
    path.write_bytes(b"ab")
    seen.record(path, "data", "digest", before)
    assert not seen.current
    if os.name == "posix":
        link = tmp_path / "link"
        link.symlink_to(path)
        assert seen.stamp(link) is None


def test_lake_reuses_local_catalog_and_checks_only_appended_files(tmp_path, monkeypatch):
    import duckdb
    from fdl import fetch

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FDL_AUTHOR_NAME", "Test")
    cli.main(["init", "--name", "demo"])
    project = Project(tmp_path)
    project.write_source({
        **project.source(), "licenses": ["CC0-1.0"],
        "fdl:ducklake": {"catalog": "metadata.db", "path": "tables/"},
    })

    def write(sql):
        with duckdb.connect() as db:
            db.execute("LOAD ducklake")
            db.execute(
                f"ATTACH 'ducklake:{tmp_path / 'metadata.db'}' AS lake "
                f"(DATA_PATH '{tmp_path}/tables/', DATA_INLINING_ROW_LIMIT 0)"
            )
            db.execute(sql)
            db.execute("DETACH lake")

    write("CREATE TABLE lake.main.a AS SELECT 1 AS x")
    cli.main(["commit", "-m", "initial"])
    parent = project.head()
    with monkeypatch.context() as patch:
        def unexpected(*args):
            raise AssertionError("the local catalog is already kept")
        patch.setattr(fetch, "_copy_latest", unexpected)
        cli.main(["commit", "-m", "unchanged"])
        assert project.head() == parent

    calls = []
    original = bounds.matches_schema

    def counted(path, fields):
        calls.append(path)
        return original(path, fields)

    monkeypatch.setattr(bounds, "matches_schema", counted)
    write("INSERT INTO lake.main.a VALUES (2)")
    cli.main(["commit", "-m", "append"])
    assert len(calls) == 1
    assert len(project.commit_manifest(project.head()).tables["main.a"]) == 2
    write("ALTER TABLE lake.main.a RENAME COLUMN x TO y")
    cli.main(["commit", "-m", "rename"])
    assert len(calls) > 1
    assert not (project.commit_dir(project.head()) / "catalog/main.a/direct").exists()
