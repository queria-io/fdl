"""A package can publish a model over a locked input without copying its tables."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from test_lifecycle_full import (
    V2_MANIFEST_SCHEMA, fdl, file_url, read_json, run, sha256_hex, write_json,
)


MODEL = b"""version: 0.3.0.dev0
name: financials
datasets:
  - name: sales
    source:
      kind: table
      identifier: [shop, main, sales]
    metrics:
      - name: revenue
        expression: {sql: 'SUM(source.amount)'}
"""


def test_publish_and_restore_model_only_package(tmp_path: Path) -> None:
    shop = tmp_path / "shop"
    sales = tmp_path / "sales.csv"
    sales.write_text("amount\n10\n", encoding="utf-8")
    fdl(shop, ["init"])
    fdl(shop, ["host", "add", "../input"])
    fdl(shop, ["table", "add", str(sales)])
    fdl(shop, ["publish"])
    upstream = tmp_path / "input"
    release = read_json(upstream / "datapackage.json")["resources"][0]

    root = tmp_path / "analysis"
    site = tmp_path / "site"
    fdl(root, ["init"])
    (root / "README.md").unlink()
    fdl(root, ["host", "add", "../site", "--url", file_url(site)])
    fdl(root, ["add", "shop", file_url(upstream), "--version", "^1.0.0"])
    fdl(root, ["lock"])
    pin = read_json(root / "fdl-lock.json")["dependencies"]["shop"]
    assert pin["commit"] == release["fdl:commit"]
    source = root / "datapackage.json"
    model = root / "semantic/financials.ossie.yml"
    model.parent.mkdir()
    model.write_bytes(MODEL)
    package = read_json(source)
    item = {"name": "financials", "path": "semantic/financials.ossie.yml"}
    package["resources"] = [item]
    write_json(source, package)

    def publish(cid: str, path: str, content: bytes, expected_pin: dict) -> str:
        fdl(root, ["push"])
        descriptor = read_json(site / f"datapackage-{cid}.json")
        Draft202012Validator(read_json(V2_MANIFEST_SCHEMA)).validate(descriptor)
        assert descriptor["dependencies"] == [
            {"name": "shop", **{k: expected_pin[k] for k in ("url", "id", "version", "commit", "hash")}}
        ]
        res, = descriptor["resources"]
        digest = sha256_hex(content)
        assert res["name"] == "financials"
        assert "fdl:sourcePath" not in res
        assert read_json(site / f"commits/{cid}/recovery.json")["files"]["financials"] == path
        assert res["path"] == f"assets/{digest}"
        assert res["hash"] == f"sha256:{digest}"
        assert res["bytes"] == len(content)
        assert res["mediatype"] == "application/yaml"
        assert res["format"] == "yaml"
        assert (site / res["path"]).read_bytes() == content
        assert not (site / "tables").exists()
        assert not (site / "rest").exists()
        fdl(root, ["publish", cid])
        latest = read_json(site / "datapackage.json")["resources"][-1]
        assert latest["fdl:commit"] == cid
        assert json.loads(fdl(root, ["url", "--from", file_url(site)])) == {
            "version": latest["name"],
            "commit": cid,
            "manifest": f"{site.resolve().as_uri()}/datapackage-{cid}.json",
        }
        return latest["name"]

    fdl(root, ["check"])
    first = fdl(root, ["commit"]).strip()
    assert fdl(root, ["commit"]).strip() == "nothing to commit"
    # Push must use the snapshot, even after the original file has moved.
    moved = root / "moved.yml"
    model.rename(moved)
    first_version = publish(first, item["path"], MODEL, pin)
    package["resources"] = [{**item, "path": moved.name}]
    write_json(source, package)
    assert fdl(root, ["commit"]).strip() == "nothing to commit"
    assert "resource financials" not in fdl(root, ["status"])
    package["resources"][0]["title"] = "Updated description"
    write_json(source, package)
    second = fdl(root, ["commit"]).strip()
    assert "resource financials" in fdl(root, ["diff", first, second])
    second_version = publish(second, moved.name, MODEL, pin)
    # Change the pinned input too. A restore must not re-resolve the range to latest.
    sales.write_text("amount\n20\n", encoding="utf-8")
    fdl(shop, ["table", "add", str(sales), "--replace"])
    fdl(shop, ["publish"])
    fdl(root, ["update"])
    updated = read_json(root / "fdl-lock.json")["dependencies"]["shop"]
    assert updated["commit"] != pin["commit"]
    changed = MODEL.replace(b"SUM", b"MAX")
    moved.write_bytes(changed)
    third = fdl(root, ["commit"]).strip()
    third_version = publish(third, moved.name, changed, updated)
    assert "resource financials: changed" in fdl(root, ["diff", second_version, third_version])

    # Discard the local blob to require recovery from the published copy.
    (root / ".fdl/assets" / sha256_hex(MODEL)).unlink()
    restore = ["restore", first_version, "-m", "Recover sum"]
    model.write_bytes(b"untracked")
    assert run(root, restore).returncode != 0
    assert model.read_bytes() == b"untracked"
    assert moved.read_bytes() == changed
    model.unlink()
    restored = fdl(root, restore).strip()
    assert model.read_bytes() == MODEL
    assert not moved.exists()
    assert read_json(source)["resources"] == [item]
    assert read_json(root / "fdl-lock.json")["dependencies"]["shop"] == pin
    # Keep the sole remaining reference in a pushed, unpublished commit.
    fdl(root, ["push"])
    fdl(root, ["host", "expire", first_version, second_version, "--yes"])
    assert (site / "assets" / sha256_hex(MODEL)).read_bytes() == MODEL
    publish(restored, item["path"], MODEL, pin)
    assert fdl(root, ["commit"]).strip() == "nothing to commit"

    fdl(root, ["host", "expire", third_version, "--yes"])
    assert not (site / "assets" / sha256_hex(changed)).exists()
    assert (site / "assets" / sha256_hex(MODEL)).read_bytes() == MODEL
    assert (site / f"datapackage-{restored}.json").is_file()
    assert (upstream / release["path"]).is_file()


def test_files_share_bytes_but_not_names_with_a_working_table(tmp_path: Path) -> None:
    root = tmp_path / "mixed"
    site = tmp_path / "site"
    fdl(root, ["init"])
    fdl(root, ["host", "add", "../site"])
    sales = tmp_path / "sales.csv"
    sales.write_text("amount\n10\n", encoding="utf-8")
    fdl(root, ["table", "add", str(sales)])
    content = b"\x00\xff\r\n"
    source = root / "datapackage.json"
    package = read_json(source)
    for name in ("one", "two"):
        path = f"{name}.bin"
        (root / path).write_bytes(content)
        package["resources"].append({"name": name, "path": path, "title": name.upper()})
    write_json(source, package)
    cid = fdl(root, ["commit"]).strip()
    fdl(root, ["push"])
    fdl(root, ["publish"])
    items = {r["name"]: r for r in read_json(site / f"datapackage-{cid}.json")["resources"]}
    assert items["main.sales"]["type"] == "table"
    assert items["one"]["path"] == items["two"]["path"] == f"assets/{sha256_hex(content)}"
    assert (site / items["one"]["path"]).read_bytes() == content
    for name in ("one", "two"):
        assert "fdl:sourcePath" not in items[name]
        assert read_json(site / f"commits/{cid}/recovery.json")["files"][name] == f"{name}.bin"
        assert items[name]["title"] == name.upper()


def test_restore_across_first_working_table(tmp_path: Path) -> None:
    root = tmp_path / "analysis"
    fdl(root, ["init"])
    fdl(root, ["host", "add", "../site"])
    package = read_json(root / "datapackage.json")
    package["resources"] = [{"name": "financials", "path": "sales.ossie.yml"}]
    write_json(root / "datapackage.json", package)
    model = root / "sales.ossie.yml"
    model.write_bytes(MODEL)
    initial = fdl(root, ["publish"]).split()[-1]
    sales = tmp_path / "sales.csv"
    sales.write_text("amount\n10\n", encoding="utf-8")
    fdl(root, ["table", "add", str(sales)])
    model.write_bytes(MODEL.replace(b"SUM", b"MAX"))
    mixed = fdl(root, ["publish"]).split()[-1]
    db = root / ".fdl/metadata.db"
    before = sha256_hex(db.read_bytes())
    fdl(root, ["restore", initial, "-m", "Return to external inputs"])
    assert not db.exists()
    saved, = (root / ".fdl").glob("restore-*/metadata.db")
    assert sha256_hex(saved.read_bytes()) == before
    assert model.read_bytes() == MODEL
    assert fdl(root, ["commit"]).strip() == "nothing to commit"
    fdl(root, ["publish"])
    fdl(root, ["restore", mixed, "-m", "Resume local sales"])
    assert db.is_file()
    assert model.read_bytes() == MODEL.replace(b"SUM", b"MAX")
    assert fdl(root, ["commit"]).strip() == "nothing to commit"


def test_dependencies_only_restore_expire_and_major_removal(tmp_path: Path) -> None:
    shop, root = tmp_path / "shop", tmp_path / "bundle"
    site, upstream = tmp_path / "site", tmp_path / "input"
    fdl(shop, ["init"])
    fdl(shop, ["host", "add", "../input"])
    sales = shop / "sales.csv"
    write_json(shop / "datapackage.json", {**read_json(shop / "datapackage.json"),
               "resources": [{"name":"sales", "path":"sales.csv"}]})
    sales.write_text("amount\n10\n", encoding="utf-8")
    fdl(shop, ["publish"])
    fdl(root, ["init"])
    (root / "README.md").unlink()
    source, lock = root / "datapackage.json", root / "fdl-lock.json"
    package = read_json(source)
    package.pop("resources", None)
    write_json(source, package)
    assert "nothing to commit" in run(root, ["commit"]).stderr
    fdl(root, ["host", "add", "../site", "--url", file_url(site)])
    fdl(root, ["add", "shop", file_url(upstream), "--version", "^1.0.0"])
    original = read_json(lock)
    fdl(root, ["check"])
    first = fdl(root, ["commit"]).strip()
    fdl(root, ["push"])
    assert "as 1.0.0" in fdl(root, ["publish", first])
    descriptor = read_json(site / f"datapackage-{first}.json")
    assert descriptor["resources"] == []
    Draft202012Validator(read_json(V2_MANIFEST_SCHEMA)).validate(descriptor)
    assert not (site / "rest").exists()
    assert "fdl:catalog" not in read_json(site / "datapackage.json")["resources"][0]
    assert "catalog" not in json.loads(fdl(root, ["url"]))
    assert not (site / "tables").exists()
    sales.write_text("amount\n20\n", encoding="utf-8")
    fdl(shop, ["publish"])
    fdl(root, ["update"])
    assert read_json(lock) != original
    second = fdl(root, ["commit"]).strip()
    assert "dependency shop" in fdl(root, ["diff", first, second])
    assert "as 1.0.1" in fdl(root, ["publish", second])
    # The dependency must not be contacted during restore or expiration.
    upstream.rename(tmp_path / "offline")
    restored = fdl(root, ["restore", "1.0.0", "-m", "Restore pins"]).strip()
    assert read_json(lock) == original
    assert "as 1.0.2" in fdl(root, ["publish", restored])
    assert fdl(root, ["commit"]).strip() == "nothing to commit"
    fdl(root, ["host", "expire", "1.0.0", "1.0.1", "--yes"])
    assert not (site / f"datapackage-{first}.json").exists()
    assert (site / f"datapackage-{restored}.json").is_file()
    assert (tmp_path / "offline/datapackage.json").is_file()
    package = read_json(source)
    (root / "model.sql").write_text("select 1", encoding="utf-8")
    write_json(source, {**package, "resources": [{"name": "model", "path": "model.sql"}]})
    assert "as 1.1.0" in fdl(root, ["publish"])
    write_json(source, package)
    assert "as 2.0.0" in fdl(root, ["publish"])
