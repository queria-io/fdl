"""Local text-table builds through both entry points."""

import json

import duckdb
import pytest
from typer.testing import CliRunner

from fdl import build, layout, repo
from fdl.cli import app
from fdl.stores import LocalStore

AUTHOR = {"name": "tester"}


def test_build(tmp_path):
    root = tmp_path / "data"
    store = LocalStore(root)
    tables = {"items": [{"select": "001", "title": "東京"}, {"title": "a'b", "select": "002"}],
              "other": [{"id": "xyz"}]}
    first = build.write_tables(root, tables, author=AUTHOR, message="First")
    files = set(root.rglob("*.parquet"))
    assert len(files) == 2
    assert build.write_tables(root, tables, author=AUTHOR, message="Same").id == first.id
    assert files == set(root.rglob("*.parquet"))
    # Keep the column order (defined by the first row) when changing row order.
    reversed_rows = [{"select": "002", "title": "a'b"}, tables["items"][0]]
    again = build.write_tables(root, {"items": reversed_rows}, author=AUTHOR, message="Reordered")
    assert again.id == first.id
    second = build.write_tables(root, {"items": [{"select": "003", "title": "大阪"}]},
                                author=AUTHOR, message="Next")
    assert second.parents == (first.id,)
    assert repo.head(store).id == second.id
    for version, expected in [(first, [("001", "東京"), ("002", "a'b")]), (second, [("003", "大阪")])]:
        index = json.loads(store.get(f"versions/{version.id}/tables.json"))["tables"]
        with duckdb.connect() as db:
            for name, rows in [("items", expected), ("other", [("xyz",)])]:
                files = index["main." + name]["files"]
                assert len(files) == 1
                path = root / layout.DATA_DIR / files[0]["path"]
                assert db.read_parquet(str(path)).fetchall() == rows


def test_command(tmp_path):
    args = ["write-tables", str(tmp_path), "--author", "tester", "-m", "Build"]
    runner = CliRunner()
    result = runner.invoke(app, args, input='{"a":[{"id":"1"}]}')
    assert result.exit_code == 0, result.output
    version = repo.head(LocalStore(tmp_path))
    assert result.stdout.strip() == version.id
    for bad in ['{}', '{"a":[]}', '{"a":[null]}', '{"a":[{}]}', '{"x":[{"id":2}]}',
                '{"x":[{"a":"1"},{"b":"2"}]}', '{"a":[{"bad-key":"x"}]}',
                '{"a":[{"id":"1","id":"2"}]}', '{"a":[{"id":"1","ID":"2"}]}']:
        assert runner.invoke(app, args, input=bad).exit_code != 0
        assert repo.head(LocalStore(tmp_path)).id == version.id


def test_refuses_non_dataset_and_urls(tmp_path):
    (tmp_path / "keep").touch()
    for path in [tmp_path, "s3://example/data"]:
        with pytest.raises(ValueError):
            build.write_tables(path, {"a": [{"id":"1"}]}, author=AUTHOR, message="Build")


def test_failed_commit_does_not_publish_partial_batch(tmp_path, monkeypatch):
    store = LocalStore(tmp_path)
    old = build.write_tables(tmp_path, {"a": [{"v": "old"}]}, author=AUTHOR, message="First")
    files = set(tmp_path.rglob("*.parquet"))

    def fail(*args, **kwargs):
        raise repo.RepoError("commit failed")

    monkeypatch.setattr(repo, "commit", fail)
    with pytest.raises(repo.RepoError, match="commit failed"):
        build.write_tables(
            tmp_path, {"a": [{"v": "new"}], "b": [{"v": "new"}]}, author=AUTHOR, message="Next"
        )
    assert repo.head(store).id == old.id
    assert set(tmp_path.rglob("*.parquet")) == files


def test_replace_related_tables_and_restore(tmp_path):
    store = LocalStore(tmp_path)

    def save(items, links):
        return build.write_tables(
            tmp_path, {"items": items, "links": links}, author=AUTHOR, message="Update"
        )

    items = [{"id": "001", "title": "Tea"}, {"id": "002", "title": "Coffee"}]
    links = [{"item": row["id"], "tag": "drink"} for row in items]
    first = save(items, links)
    edited = save([items[0], {"id": "002", "title": "Decaf"}], links)
    with pytest.raises(ValueError, match="links"):
        save(items[:1], [])
    assert repo.head(store).id == edited.id
    reduced = save(items[:1], links[:1])
    restored = save(items, links)
    assert repo.head(store).id == restored.id

    # Read all versions after the last update, including the withdrawn row.
    previous = None
    for version, titles in [
        (first, ["Tea", "Coffee"]),
        (edited, ["Tea", "Decaf"]),
        (reduced, ["Tea"]),
        (restored, ["Tea", "Coffee"]),
    ]:
        if previous is not None:
            assert version.parents == (previous.id,)
        previous = version
        tables = json.loads(store.get(f"versions/{version.id}/tables.json"))["tables"]
        with duckdb.connect() as db:
            for name, expected in [
                ("items", [(row["id"], title) for row, title in zip(items, titles)]),
                ("links", [(row["id"], "drink") for row in items[:len(titles)]]),
            ]:
                paths = [str(tmp_path / layout.DATA_DIR / f["path"]) for f in tables["main." + name]["files"]]
                assert sorted(db.read_parquet(paths).fetchall()) == expected
