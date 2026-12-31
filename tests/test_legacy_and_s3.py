"""Tests for legacy Rust-generated fixtures (alpha.8 / rc.1 / rc.2), repackage, and S3 writer locks."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import boto3
from moto import mock_aws
import pytest

from fdl import host as host_mod, local, manifest, store as store_mod
from fdl.errors import FdlError
from fdl.uuidv7 import now_v7

FDL_BIN = str(Path(sys.executable).with_name("fdl"))
FIXTURES = Path(__file__).resolve().parent.parent / "crates" / "fdl" / "tests" / "fixtures" / "legacy"


def run_fdl(cwd: Path, *args: str, env_extra: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, FDL_AUTHOR_NAME="Test Author")
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [FDL_BIN, *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=check,
        timeout=60,
    )


def _stage_legacy_host(tmp_path: Path, variant: str) -> tuple[Path, Path]:
    """Copy a Rust-generated legacy host fixture (alpha.8 / rc.1 / rc.2) into tmp_path."""
    site = tmp_path / "site"
    site.mkdir()
    shutil.copytree(FIXTURES / "common", site, dirs_exist_ok=True)
    shutil.copytree(FIXTURES / variant, site, dirs_exist_ok=True)
    shutil.copytree(FIXTURES / "published" / variant, site, dirs_exist_ok=True)

    work = tmp_path / "proj"
    work.mkdir()
    # Extract dataset id from the fixture's datapackage or manifest
    vlist = json.loads((site / "datapackage.json").read_text())
    entry = vlist["resources"][0]
    m_raw = json.loads((site / entry["path"]).read_text())
    ds_id = m_raw.get("id") or m_raw.get("fdl:id")
    (work / "datapackage.json").write_text(
        json.dumps(
            {
                "$schema": manifest.DATASET_SCHEMA,
                "id": ds_id,
                "name": m_raw.get("name", "shop"),
                "fdl:publish": {
                    "default": {
                        "url": "https://example.com/shop/",
                        "store": str(site),
                    }
                },
                "resources": [],
            },
            indent=2,
        )
    )
    return work, site


@pytest.mark.parametrize("variant", ["alpha.8", "rc.1", "rc.2"])
def test_read_and_repackage_rust_legacy_fixtures(tmp_path: Path, variant: str) -> None:
    work, site = _stage_legacy_host(tmp_path, variant)

    # 1. `fdl log` and `fdl url` must read Rust-generated legacy hosts cleanly
    log_out = run_fdl(work, "log").stdout
    assert "1.0.0" in log_out
    url_out = run_fdl(work, "url").stdout
    assert "https://example.com/shop/rest" in url_out

    # 2. Load snapshot via local.remote (validates Iceberg v3 Avro + Puffin Roaring64 written by Rust!)
    vlist = json.loads((site / "datapackage.json").read_text())
    entry = vlist["resources"][0]
    raw_desc = manifest.parse_manifest((site / entry["path"]).read_bytes())
    h = host_mod.Host("default", "https://example.com/shop/", store_mod.LocalStore(site))
    snap = local.remote(h, raw_desc)
    assert set(snap.tables.keys()) == {"main.plain", "main.trimmed"}
    trimmed = snap.tables["main.trimmed"][0]
    assert trimmed.rows == 3
    assert trimmed.deletes is not None
    assert trimmed.deletes.rows == 1

    # 3. `fdl repackage` upgrades alpha.8; rc.1/rc.2 already use MANIFEST_SCHEMA at root
    rep = run_fdl(work, "repackage", "--to", "default", "-m", f"repackage {variant}")
    if variant == "alpha.8":
        new_cid = rep.stdout.strip()
        assert len(new_cid) == 36
        # Publish repackaged commit -> 1.0.1 (no data/schema change, or patch)
        pub = run_fdl(work, "publish", new_cid).stdout
        assert "published" in pub
        # Expire 1.0.0 while keeping repackaged 1.0.1 intact
        run_fdl(work, "expire", "1.0.0", "--yes")
        assert (site / f"datapackage-{new_cid}.json").is_file()
    else:
        assert "nothing to repackage" in rep.stdout


@mock_aws
def test_s3_writer_lock_and_unlock_recovery() -> None:
    client = boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    client.create_bucket(Bucket="fdl-test")

    s3 = store_mod.S3Store(
        bucket="fdl-test",
        prefix="ds",
        region="us-east-1",
        endpoint=None,
        access_key_id="test",
        secret_access_key="test",
        retries=1,
    )

    # Exclusive lock acquires, runs, and releases cleanly even on exception
    with pytest.raises(RuntimeError, match="boom"):
        def _fail() -> None:
            assert not s3._claim(store_mod._make_writer())
            raise RuntimeError("boom")

        s3.exclusive(_fail)

    # After release, another exclusive run succeeds
    assert s3.exclusive(lambda: "ok") == "ok"

    # Simulate a stranded writer lock and verify inspect + unlock + active-heartbeat veto
    writer = store_mod._make_writer()
    assert s3._claim(writer)
    status = s3.unlock(None)
    assert writer["owner"] in status
    assert writer["source"] in status

    # Wrong UUID is rejected
    with pytest.raises(FdlError, match="owner does not match"):
        s3.observe_lock(now_v7(), lambda _: None)

    # Active heartbeat during observation vetoes unlock
    owner_uuid = store_mod.uuid.UUID(writer["owner"])
    with pytest.raises(FdlError, match="writer lock changed"):
        s3.observe_lock(owner_uuid, lambda _: s3._heartbeat(writer))

    # Stale lock (no heartbeat during observation) is released cleanly
    released = s3.observe_lock(owner_uuid, lambda _: None)
    assert f"released {store_mod.WRITER}" in released
    assert "is free" in s3.unlock(None)
