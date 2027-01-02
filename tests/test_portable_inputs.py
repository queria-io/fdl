"""HTTP distributions must not expose absolute paths in dependency pins."""

from pathlib import Path

from test_lifecycle_full import fdl, file_url, read_json, run, write_json


def test_file_inputs_only_publish_to_file_hosts(tmp_path: Path) -> None:
    upstream = tmp_path / "upstream"
    src = tmp_path / "package"
    directory = tmp_path / "inputs"
    site = tmp_path / "site"
    for root in (src, upstream):
        fdl(root, ["init"])
        (root / "notes.txt").write_text("notes", encoding="utf-8")
        doc = root / "datapackage.json"
        write_json(doc, {**read_json(doc), "resources": [{"name": "notes", "path": "notes.txt"}]})
    fdl(upstream, ["host", "add", str(directory)])
    fdl(upstream, ["publish"])
    fdl(src, ["install", file_url(directory), "--name", "local_input"])
    fdl(src, ["host", "add", str(site), "--url", "https://example.org/test/"])

    def rejected(*args: str) -> None:
        out = run(src, list(args))
        assert out.returncode != 0
        assert "dependency local_input uses a file:" in out.stderr
        assert file_url(directory) not in out.stderr

    rejected("publish")
    assert not (src / ".fdl/HEAD").exists()
    assert not site.exists()
    old = fdl(src, ["commit"]).strip()
    fdl(src, ["uninstall", "local_input"])
    current = fdl(src, ["commit"]).strip()
    assert old != current
    # Explicit IDs use the frozen pins even when HEAD and working inputs changed.
    rejected("push", old)
    rejected("publish", old)
    assert not site.exists()
    # The same files are allowed in a local, explicitly file-only distribution.
    fdl(src, ["host", "add", str(site), "--url", file_url(site), "--name", "disk"])
    fdl(src, ["push", old, "--to", "disk"])
    before = {p: p.read_bytes() for p in site.rglob("*") if p.is_file()}
    # Already pushed: publish must check the commit even when no push is needed.
    rejected("publish", old)
    assert before == {p: p.read_bytes() for p in site.rglob("*") if p.is_file()}
    assert "as 1.0.0" in fdl(src, ["publish", old, "--to", "disk"])
    # Only the selected commit is distributed. Its parent can have local pins.
    destination = tmp_path / "public"
    fdl(src, ["host", "add", str(destination), "--name", "http"])
    fdl(src, ["publish", current, "--to", "http"])
    assert not (destination / f"datapackage-{old}.json").exists()
    assert file_url(directory) not in (destination / f"datapackage-{current}.json").read_text()
