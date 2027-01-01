"""Writers require recovery information, but a reader needs only Iceberg vectors."""

from pathlib import Path

from fdl.mirror import mirror
from test_lifecycle_full import ducklake, fdl, file_url, local_host, read_json, run, write_json
from test_mirror import scan


def test_delete_source_is_not_a_public_read_dependency(tmp_path: Path) -> None:
    root = ducklake(tmp_path, 0, """
        CREATE TABLE l.main.items AS SELECT unnest([1, 2, 3]) AS id;
        DELETE FROM l.main.items WHERE id = 2;
    """)
    site = tmp_path / "site"
    local_host(root, file_url(site))
    cid = fdl(root, ["commit"]).strip()
    fdl(root, ["publish", cid])
    record = site / f"commits/{cid}/recovery.json"
    recovery = read_json(record)
    source, = recovery["deletes"]["main.items"].values()
    (site / source["path"]).unlink()
    record.unlink()
    copy = tmp_path / "copy"
    mirror(site.as_uri(), copy, interval_ms=0)
    assert scan(copy, cid, "main.items") == [(1,), (3,)]
    assert "missing recovery record" in run(root, ["publish", cid]).stderr
    recovery.pop("deletes")
    write_json(record, recovery)
    assert "invalid delete source" in run(root, ["publish", cid]).stderr


def test_restore_rejects_untrusted_file_paths_before_writing(tmp_path: Path) -> None:
    root = tmp_path / "analysis"
    fdl(root, ["init"])
    fdl(root, ["host", "add", "../site"])
    project = root / "datapackage.json"
    package = read_json(project)
    package["resources"] = [{"name": "report", "path": "model.sql"}]
    write_json(project, package)
    model = root / "model.sql"
    model.write_text("select 1")
    cid = fdl(root, ["commit"]).strip()
    fdl(root, ["publish", cid])
    model.write_text("select 2")
    fdl(root, ["publish"])
    record = tmp_path / f"site/commits/{cid}/recovery.json"
    recovery = read_json(record)
    recovery["files"]["report"] = "../outside"
    write_json(record, recovery)
    assert "unsafe resource path" in run(root, ["restore", "1.0.0", "-m", "restore"]).stderr
    assert model.read_text() == "select 2"
    assert not (tmp_path / "outside").exists()


def test_profile_requires_explicit_request_for_new_commit(tmp_path: Path) -> None:
    root = ducklake(tmp_path, 0, "CREATE TABLE l.main.items AS SELECT 42 AS id;")
    site = tmp_path / "site"
    local_host(root, file_url(site))
    fdl(root, ["publish"])
    first = read_json(site / "datapackage.json")["resources"][0]
    assert not (site / "profiles").exists()
    assert all("fdl:profile" not in r for r in read_json(site / first["path"])["resources"])
    assert run(root, ["publish", first["fdl:commit"], "--profile"]).returncode != 0
    source = root / "datapackage.json"
    write_json(source, {**read_json(source), "title": "Items"})
    fdl(root, ["publish", "--profile"])
    second = read_json(site / "datapackage.json")["resources"][1]
    table, = [r for r in read_json(site / second["path"])["resources"] if r.get("type") == "table"]
    assert read_json(site / table["fdl:profile"]["path"])["rows"] == 1
