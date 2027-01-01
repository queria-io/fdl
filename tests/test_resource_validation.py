"""File resources must round-trip as opaque bytes at safe relative paths."""

from pathlib import Path

import pytest

from fdl.errors import FdlError
from fdl.file_resources import source_path, split
from test_lifecycle_full import fdl, read_json, run, write_json


@pytest.mark.parametrize("value", [
    "", "../x", "a/../x", "a//b", "./x", ".git/config", "a/.fdl/HEAD", "a/b.",
    "README.md", "datapackage.json", "FDL-LOCK.JSON", "tables/a", "NUL.txt",
    "/tmp/x", "C:/temp/x", r"a\b", "https://example.org/m", ["a", "b"],
])
def test_reject_unsafe_paths(value: object) -> None:
    with pytest.raises(FdlError):
        source_path(value)


def test_symlink_escape(tmp_path: Path) -> None:
    private = tmp_path / "elsewhere"
    private.mkdir()
    (private / "secret").write_text("private")
    root = tmp_path / "checkout"
    root.mkdir()
    try:
        (root / "link").symlink_to(private, target_is_directory=True)
    except OSError:
        pytest.skip("cannot create directory symlinks")
    with pytest.raises(FdlError, match="symbolic link"):
        split(root, {"resources": [{"name": "x", "path": "link/secret"}]})


def test_guide_links_to_file_once_and_preserves_custom_metadata(tmp_path: Path) -> None:
    root = tmp_path / "example"
    fdl(root, ["init"])
    fdl(root, ["host", "add", "../site"])
    (root / "README.md").write_text("[model](model.txt)\n", encoding="utf-8")
    model = root / "model.txt"
    model.write_bytes(b"opaque\x00\xff")
    path = root / "datapackage.json"
    package = read_json(path)
    item = {"name": "report", "path": model.name, "title": "Model",
            "description": "Version one", "format": "blob", "mediatype": "application/octet-stream"}
    package["resources"] = [item]
    write_json(path, package)
    initial = fdl(root, ["publish"]).split()[-1]
    assert fdl(root, ["commit"]).strip() == "nothing to commit"
    published = read_json(tmp_path / "site/datapackage.json")["resources"][0]
    resources = read_json(tmp_path / "site" / published["path"])["resources"]
    assert [r["name"] for r in resources] == ["README.md", "report"]
    assert resources[0]["fdl:links"] == ["report"]
    model.write_bytes(b"new")
    fdl(root, ["publish"])
    fdl(root, ["restore", initial, "-m", "Recover original"])
    assert read_json(path)["resources"] == [item]
    assert model.read_bytes() == b"opaque\x00\xff"
    assert fdl(root, ["commit"]).strip() == "nothing to commit"


def test_duplicates_fail_before_commit(tmp_path: Path) -> None:
    root = tmp_path / "example"
    fdl(root, ["init"])
    path = root / "datapackage.json"
    package = read_json(path)
    for filename in ["one.yml", "two.yml"]:
        (root / filename).write_bytes(b"model")
    for name, filename, reason in [
        ("one", "two.yml", "duplicate resource name"),
        ("two", "one.yml", "duplicate resource path"),
        ("two", "missing.yml", "missing file resource"),
    ]:
        package["resources"] = [
            {"name": "one", "path": "one.yml"}, {"name": name, "path": filename}
        ]
        write_json(path, package)
        result = run(root, ["commit"])
        assert result.returncode and reason in result.stderr


def test_partial_commits_keep_the_selected_resource_version(tmp_path: Path) -> None:
    root = tmp_path / "analysis"
    fdl(root, ["init"])
    fdl(root, ["host", "add", "../site"])
    path = root / "datapackage.json"
    package = read_json(path)
    package["resources"] = [{"name": "report", "path": "model.yml"}]
    write_json(path, package)
    model = root / "model.yml"
    model.write_bytes(b"original")
    fdl(root, ["publish"])
    model.write_bytes(b"updated")
    assert fdl(root, ["commit", "--data-only"]).strip() == "nothing to commit"
    cid = fdl(root, ["commit", "--meta-only"]).strip()
    fdl(root, ["push"])
    current = read_json(tmp_path / "site" / f"datapackage-{cid}.json")
    updated, = [r for r in current["resources"] if r["name"] == "report"]
    assert (tmp_path / "site" / updated["path"]).read_bytes() == b"updated"
