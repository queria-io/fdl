"""Linked folders, other writers' JSON, and text encodings."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from fdl import local, manifest
from fdl.project import SOURCE, Project
from fdl.uuidv7 import now_v7


def _fdl(cwd: Path, *args: str, **env: str) -> bytes:
    out = subprocess.run(
        [sys.executable, "-c", "from fdl.cli import main; main()", *args],
        cwd=cwd,
        env=dict(os.environ, **env),
        capture_output=True,
        timeout=60,
    )
    assert out.returncode == 0, out.stderr.decode("utf-8", "replace")
    return out.stdout


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    root = tmp_path / "shop"
    root.mkdir()
    _fdl(root, "init")
    source = json.loads((root / SOURCE).read_text(encoding="utf-8"))
    source.update(title="売上", licenses=["CC0-1.0"])
    (root / SOURCE).write_text(json.dumps(source), encoding="utf-8")
    (tmp_path / "sales.csv").write_text("id\n1\n", encoding="utf-8")
    return root


@pytest.mark.skipif(os.name == "nt", reason="links need a privilege on Windows")
def test_tables_folder_may_be_a_link(shop: Path, tmp_path: Path) -> None:
    (tmp_path / "disk").mkdir()
    (shop / "tables").symlink_to(tmp_path / "disk", target_is_directory=True)
    _fdl(shop, "table", "add", "../sales.csv")
    _fdl(shop, "host", "add", "../site", "--url", "https://example.org/shop/")
    _fdl(shop, "commit", "-m", "first", FDL_AUTHOR_NAME="Alice")
    _fdl(shop, "publish", FDL_AUTHOR_NAME="Alice")
    assert "datapackage.json" in os.listdir(tmp_path / "site")


def test_names_and_redirected_output_are_utf8(shop: Path, tmp_path: Path) -> None:
    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tname = 山田 花子\n", encoding="utf-8")
    # What a Windows console with a Western code page gives the command.
    env = {"PYTHONIOENCODING": "cp1252", "GIT_CONFIG_GLOBAL": str(config), "FDL_AUTHOR_NAME": ""}
    _fdl(shop, "table", "add", "../sales.csv")
    _fdl(shop, "commit", "-m", "first", **env)
    out = json.loads(_fdl(shop, "export", "--meta-only", **env).decode("utf-8"))
    assert out["title"] == "売上"
    commit = next((shop / ".fdl" / "commits").iterdir())
    text = (commit / SOURCE).read_text(encoding="utf-8")
    assert json.loads(text)["fdl:author"]["name"] == "山田 花子"


def test_another_writers_bytes_are_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / SOURCE).write_text('{"name": "shop"}', encoding="utf-8")
    project = Project.open(tmp_path)
    commit_id = str(now_v7())
    descriptor = {"name": "shop", "fdl:commit": commit_id, "resources": []}
    folder = project.commit_dir(commit_id)
    folder.mkdir(parents=True)
    (folder / SOURCE).write_text(json.dumps(descriptor), encoding="utf-8")
    opened = manifest.Snapshot(manifest.normalize_manifest(dict(descriptor)), tables={})
    monkeypatch.setattr(local, "open_commit", lambda *_: opened)
    # No newline at the end, unlike the bytes this command writes.
    published = json.dumps(descriptor, indent=2).encode()
    assert local.distribution(project, commit_id, published) == published
    changed = published.replace(b"shop", b"shoe")
    assert local.distribution(project, commit_id, changed) != changed
