"""Resource input selection, snapshotting and fail-closed changes."""
from __future__ import annotations

from pathlib import Path

import pytest

from fdl.disk import sha256_bytes
from test_lifecycle_full import fdl, run


def init(root: Path) -> Path:
    fdl(root, ["init", "--name", "papers"])
    files = root / "dist"
    files.mkdir()
    (files / "report.pdf").write_bytes(b"original")
    (files / "cover.png").write_bytes(b"cover")
    return files


def sql(root: Path, query: str) -> str:
    (root / "build.sql").write_text(query, encoding="utf-8")
    return fdl(root, ["sql", "build.sql"])


def test_collect_and_update_resources(tmp_path: Path) -> None:
    files = init(tmp_path)
    (files / "figures").mkdir()
    (files / "cover.png").rename(files / "figures" / "cover.png")
    collect = ["add", "--files", "dist", "--as", "papers"]
    fdl(tmp_path, collect)
    rows = sql(tmp_path, "SELECT name, mediatype FROM fdl.resources ORDER BY name")
    assert "papers/figures/cover.png" in rows and "image/png" in rows
    assert "papers/report.pdf" in rows and "application/pdf" in rows
    fdl(tmp_path, ["commit"])
    fdl(tmp_path, collect)
    assert fdl(tmp_path, ["commit"]).strip() == "nothing to commit"

    (files / "report.pdf").write_bytes(b"revised")
    (files / "other.pdf").write_bytes(b"revised")
    assert "--replace" in run(tmp_path, collect).stderr
    assert "papers/other.pdf" not in sql(tmp_path, "SELECT name FROM fdl.resources")
    fdl(tmp_path, [*collect, "--replace"])
    for data in [b"original", b"revised"]:
        assert (tmp_path / ".fdl/assets" / sha256_bytes(data)).read_bytes() == data
    fdl(tmp_path, ["remove", "--files", "papers/report.pdf"])
    remaining = sql(tmp_path, "SELECT name FROM fdl.resources")
    assert "report.pdf" not in remaining and "other.pdf" in remaining
    assert (files / "report.pdf").read_bytes() == b"revised"
    assert run(tmp_path, ["remove", "fdl.resources"]).returncode != 0


def test_select_only_named_files(tmp_path: Path) -> None:
    init(tmp_path)
    sql(tmp_path, "CREATE TABLE publications AS SELECT * FROM (VALUES ('report.pdf'), "
        "('report.pdf'), (NULL)) t(object_key)")
    collect = ["add", "--files", "dist", "--from", "main.publications", "--column", "object_key"]
    assert "selected 1" in fdl(tmp_path, collect)
    rows = sql(tmp_path, "SELECT name FROM fdl.resources")
    assert "report.pdf" in rows and "cover.png" not in rows
    assert not (tmp_path / ".fdl/assets" / sha256_bytes(b"cover")).exists()

    sql(tmp_path, "INSERT INTO publications VALUES ('../secrets')")
    assert "unsafe" in run(tmp_path, collect).stderr
    sql(tmp_path, "UPDATE publications SET object_key='missing.pdf'")
    assert "missing" in run(tmp_path, collect).stderr
    assert "report.pdf" in sql(tmp_path, "SELECT name FROM fdl.resources")


def test_single_resource_name_and_unsafe_inputs(tmp_path: Path) -> None:
    files = init(tmp_path)
    single = ["add", "--files", "dist/report.pdf", "--as"]
    fdl(tmp_path, [*single, "original"])
    assert "ambiguous" in run(tmp_path, [*single, "Original"]).stderr
    assert "unsafe" in run(tmp_path, [*single, "../original"]).stderr
    assert run(tmp_path, ["add", "--files", "dist", "--from", "main.reports"]).returncode != 0
    (files / ".hidden").mkdir()
    (files / ".hidden" / "key").write_bytes(b"sensitive")
    assert "unsafe" in run(tmp_path, ["add", "--files", "dist/.hidden/key"]).stderr
    (files / ".secret").write_text("sensitive", encoding="utf-8")
    assert "unsafe" in run(tmp_path, ["add", "--files", "dist"]).stderr
    assert not (tmp_path / ".fdl/assets" / sha256_bytes(b"sensitive")).exists()


def test_reject_symlink_components(tmp_path: Path) -> None:
    files = init(tmp_path)
    outside = tmp_path / "private"
    outside.mkdir()
    (outside / "data").write_bytes(b"sensitive")
    try:
        (files / "linked").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    sql(tmp_path, "CREATE TABLE paths AS SELECT 'linked/data' AS filename")
    for args in [["dist"], ["dist/linked/data"], ["dist", "--from", "paths", "--column", "filename"]]:
        assert "symbolic link" in run(tmp_path, ["add", "--files", *args]).stderr
    assert not (tmp_path / ".fdl/assets" / sha256_bytes(b"sensitive")).exists()
