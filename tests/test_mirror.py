"""mirror: copy the default branch of a dataset to another store and follow it."""

from __future__ import annotations

from pathlib import Path

import pytest

from fdl import layout, refs, repo
from fdl.mirror import mirror
from fdl.stores import LocalStore

from test_repo import build, commit, pushed_chain, remote  # noqa: F401


@pytest.fixture
def copy(tmp_path: Path) -> LocalStore:
    return LocalStore(tmp_path / "copy")


def test_a_copy_reads_as_the_origin_does(tmp_path: Path, remote, copy) -> None:  # noqa: F811
    first = pushed_chain(tmp_path, remote, 1)[0]
    result = mirror(remote, copy)

    assert result.version == first.id
    assert repo.head(copy) == repo.head(remote)
    assert copy.get("refs/heads/main") == f"{first.id}\n".encode()
    assert copy.get(layout.HEAD) == remote.get(layout.HEAD)
    assert copy.get(layout.version_record(first.id)) == remote.get(layout.version_record(first.id))
    # The data files are in the copy, under the same names
    assert any(key.startswith("tables/") for key in result.copied)


def test_refs_move_last(tmp_path: Path, remote, copy) -> None:  # noqa: F811
    pushed_chain(tmp_path, remote, 1)
    order: list[str] = []
    put = copy.put

    def recording(key, data, **kwargs):
        order.append(key)
        return put(key, data, **kwargs)

    copy.put = recording  # type: ignore[method-assign]
    mirror(remote, copy)
    assert order.index("refs/heads/main") > order.index("fdl.json")
    assert order.index("refs/heads/main") > max(i for i, k in enumerate(order) if k.startswith("versions/"))


def test_following_the_origin_copies_only_what_is_new(tmp_path: Path, remote, copy) -> None:  # noqa: F811
    first = pushed_chain(tmp_path, remote, 1)[0]
    mirror(remote, copy)

    build(tmp_path / "work.sqlite", remote, "INSERT INTO lake.main.towns VALUES (2)")
    second = commit(tmp_path, remote, parent=first, message="second")
    repo.push(remote, tmp_path / "local" / second.id, second)
    again = mirror(remote, copy)

    assert again.version == second.id
    assert again.skipped >= 1
    assert copy.get("refs/heads/main") == f"{second.id}\n".encode()
    # Nothing to do the third time but the refs it already holds
    last = mirror(remote, copy)
    assert [k for k in last.copied if k.startswith("tables/") or k.startswith("versions/")] == []


def test_prune_deletes_what_the_copied_version_does_not_read(tmp_path: Path, remote, copy) -> None:  # noqa: F811
    first = pushed_chain(tmp_path, remote, 1)[0]
    mirror(remote, copy)
    copy.put("tables/main/old/ducklake-old.parquet", b"x")
    result = mirror(remote, copy, prune=True)

    assert result.deleted == ["tables/main/old/ducklake-old.parquet"]
    assert copy.head("tables/main/old/ducklake-old.parquet") is None
    assert copy.head(layout.version_record(first.id)) is not None


def test_a_metadata_file_that_does_not_match_is_refused(tmp_path: Path, remote, copy) -> None:  # noqa: F811
    first = pushed_chain(tmp_path, remote, 1)[0]
    remote.put(layout.version_metadata(first), b"changed")
    with pytest.raises(repo.RepoError, match="sha256"):
        mirror(remote, copy)
    assert refs.read(copy, "refs/heads/main") is None


def test_the_cli_copies_from_a_host_over_http(tmp_path: Path, remote, monkeypatch) -> None:  # noqa: F811
    from http_repo import TOKEN, serve
    from typer.testing import CliRunner

    from fdl.cli import app

    first = pushed_chain(tmp_path, remote, 1)[0]
    server = serve(remote)
    monkeypatch.setenv("FDL_TOKEN", TOKEN)
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        result = CliRunner().invoke(app, ["mirror", url, str(tmp_path / "copy"), "--per-minute", "6000"])
    finally:
        server.shutdown()

    assert result.exit_code == 0, result.output
    assert first.id in result.output
    assert repo.head(LocalStore(tmp_path / "copy")) == first
