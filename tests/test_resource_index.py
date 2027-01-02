"""A file referenced only by the Iceberg index must survive expiration."""
from pathlib import Path

from test_lifecycle_full import fdl, file_url, local_host, read_json, resource, run, sha256_hex, write_json


def test_iceberg_only_retention_and_restore(tmp_path: Path):
    root, site = tmp_path / "ds", tmp_path / "site"
    fdl(root, ["init"])
    local_host(root, file_url(site))
    pdf = root / "whitepaper.pdf"
    pdf.write_bytes(b"%PDF-1.4\noriginal")
    original = sha256_hex(pdf.read_bytes())
    obj = site / "assets" / original
    package = root / "datapackage.json"
    doc = read_json(package)
    doc["resources"] = [{"name": "old", "path": pdf.name}]
    write_json(package, doc)

    def release():
        fdl(root, ["publish"])
        last = read_json(site / "datapackage.json")["resources"][-1]
        return last["name"], read_json(site / last["path"])

    first, _ = release()
    doc["resources"] = []
    write_json(package, doc)
    fdl(root, ["add", "--files", str(pdf)])
    (root / "build.sql").write_text("CREATE TABLE reports AS SELECT 'whitepaper.pdf' AS pdf;")
    fdl(root, ["sql", str(root / "build.sql")])
    (root / "reports.fdl.yml").write_text(
        "table: main.reports\nforeign_keys:\n  - fields: [pdf]\n"
        "    reference: {resource: fdl.resources, fields: [name]}\n"
    )
    second, desc = release()
    assert resource(desc, "fdl.resources")["schema"]["primaryKey"] == ["name"]
    assert all(r.get("path") != f"assets/{original}" for r in desc["resources"])
    fdl(root, ["host", "expire", first, "--yes"])
    assert obj.read_bytes() == pdf.read_bytes()
    pdf.write_bytes(b"%PDF-1.4\nreplacement")
    changed = site / "assets" / sha256_hex(pdf.read_bytes())
    fdl(root, ["add", "--files", str(pdf), "--replace"])
    third, _ = release()
    assert changed.read_bytes() == pdf.read_bytes()
    changed.write_bytes(b"!" * len(pdf.read_bytes()))
    assert "corrupt resource" in run(root, ["publish", (root / ".fdl/HEAD").read_text().strip()]).stderr
    changed.write_bytes(pdf.read_bytes())
    cache = root / ".fdl" / "assets" / original
    cache.unlink()
    fdl(root, ["restore", second, "-m", "recover"])
    assert cache.read_bytes() == obj.read_bytes()
    fdl(root, ["push"])
    fdl(root, ["host", "expire", second, "--yes"])
    assert obj.exists()
    fdl(root, ["publish"])
    fdl(root, ["host", "expire", third, "--yes"])
    assert obj.exists() and not changed.exists()
    fdl(root, ["remove", "--files", pdf.name])
    for command in ("check", "commit"):
        assert "unmatched rows" in run(root, [command]).stderr


def test_invalid_index_blocks_expiration_and_mirror_keeps_only_live_files(tmp_path: Path):
    from fdl.mirror import mirror

    root, site = tmp_path / "ds", tmp_path / "site"
    fdl(root, ["init"])
    local_host(root, file_url(site))
    files = root / "files"
    files.mkdir()
    (files / "a.pdf").write_bytes(b"a")
    (files / "b.pdf").write_bytes(b"b")
    fdl(root, ["add", "--files", "files"])
    fdl(root, ["publish"])
    fdl(root, ["remove", "--files", "a.pdf"])
    fdl(root, ["publish"])
    latest = read_json(site / "datapackage.json")["resources"][-1]["name"]
    offline = tmp_path / "mirror"
    mirror(site.as_uri(), offline, latest)
    a, b = [Path("assets", sha256_hex(x)) for x in (b"a", b"b")]
    assert (offline / b).read_bytes() == b"b" and not (offline / a).exists()
    part = next(p for p in (site / "tables").rglob("*.parquet") if not p.name.endswith("-delete.parquet"))
    original = part.read_bytes()
    part.write_bytes(b"x" * len(original))
    expire = ["host", "expire", "1.0.0", "--yes"]
    assert "corrupt fdl.resources" in run(root, expire).stderr
    assert (site / a).exists() and (site / b).exists()
    part.write_bytes(original)
    fdl(root, expire)
    assert not (site / a).exists() and (site / b).exists()


def test_resource_annotations_and_collisions(tmp_path: Path):
    root = tmp_path / "ds"
    fdl(root, ["init"])
    (root / "guide.pdf").write_bytes(b"guide")
    (root / "create.sql").write_text("CREATE TABLE reports AS SELECT 17 AS id")
    fdl(root, ["sql", "create.sql"])
    (root / "reports.fdl.yml").write_text("table: main.reports\nresources: [guide.pdf]\n")
    cid = fdl(root, ["commit"]).strip()
    data = read_json(root / ".fdl" / "commits" / cid / "datapackage.json")
    assert resource(data, "guide.pdf")["fdl:about"] == ["main.reports"]
    assert "resources" not in resource(data, "main.reports")
    fdl(root, ["add", "--files", "guide.pdf"])
    for command in ["check", "commit"]:
        assert "duplicate resource name" in run(root, [command]).stderr


def test_resource_cache_under_linked_workspace(tmp_path: Path):
    import pytest

    real = tmp_path / "workspace"
    real.mkdir()
    link = tmp_path / "alias"
    try:
        link.symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks unavailable")
    root = link / "example"
    fdl(root, ["init"])
    (root / "example.pdf").write_bytes(b"%PDF-1.4\nexample")
    fdl(root, ["add", "--files", "example.pdf"])
    fdl(root, ["commit"])
    cache = root / ".fdl/assets"
    target = real / "external"
    cache.rename(target)
    cache.symlink_to(target, target_is_directory=True)
    assert "unsafe resource cache path" in run(root, ["commit"]).stderr
