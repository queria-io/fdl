"""S3 writer locks."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import boto3
from moto import mock_aws
import pytest

from fdl import store as store_mod
from fdl.errors import FdlError
from fdl.uuidv7 import now_v7

FDL_BIN = str(Path(sys.executable).with_name("fdl"))


def run_fdl(cwd: Path, *args: str, env_extra: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, FDL_AUTHOR_NAME="Test Author")
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [FDL_BIN, *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        encoding="utf-8",
        check=check,
        timeout=60,
    )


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
