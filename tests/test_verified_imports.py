"""DuckLake is the sole source of table files and their reusable hashes."""

import duckdb

from fdl import cli, commit, manifest
from fdl.project import Project


def test_lake_reuses_local_catalog_and_checks_only_appended_files(tmp_path, monkeypatch):
    from fdl import fetch

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FDL_AUTHOR_NAME", "Test")
    cli.main(["init", "--name", "demo"])
    project = Project(tmp_path)
    project.write_source({**project.source(), "licenses": ["CC0-1.0"]})
    project.write_settings({"ducklake": {"catalog": "metadata.db", "path": "tables/"}})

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
    original = commit.sha256_file

    def counted(path):
        calls.append(path)
        return original(path)

    monkeypatch.setattr(commit, "sha256_file", counted)
    write("INSERT INTO lake.main.a VALUES (2)")
    cli.main(["commit", "-m", "append"])
    assert len(calls) == 1
    assert len(project.commit_manifest(project.head()).tables["main.a"]) == 2
    write("ALTER TABLE lake.main.a RENAME COLUMN x TO y")
    cli.main(["commit", "-m", "rename"])
    assert len(calls) == 1
    assert not (project.commit_dir(project.head()) / "catalog/main.a/direct").exists()


def test_managed_imports_reuse_ducklake_hashes_without_local_observations(tmp_path, monkeypatch):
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
    table, = manifest.tables(snapshot.descriptor)
    assert "path" not in table and "fdl:files" not in table
    assert snapshot.tables["main.items"][0].file.hash

    def unexpected(path):
        raise AssertionError(f"unchanged DuckLake file read again: {path}")

    monkeypatch.setattr(commit, "sha256_file", unexpected)
    cli.main(["commit", "-m", "same"])
    assert project.head() == parent
    (tmp_path / "items.fdl.yml").write_text("table: main.items\ndescription: Items\n")
    cli.main(["commit", "-m", "describe"])
    assert project.head() != parent
    assert project.commit_manifest(project.head()).tables == snapshot.tables
    assert not (tmp_path / ".fdl/file-stat.json").exists()
