"""Local publication in development and stable release series."""

import json
import os
from pathlib import Path
import subprocess
import sys

from fdl.semver import Version, VersionReq


def test_development_versions(tmp_path: Path) -> None:
    root = tmp_path / "project"
    site = tmp_path / "site"
    index = site / "datapackage.json"
    csv = tmp_path / "sales.csv"

    def fdl(*args: str, fails: bool = False) -> str:
        result = subprocess.run(
            [str(Path(sys.executable).with_name("fdl")), "-C", str(root), *args],
            env={**os.environ, "FDL_AUTHOR_NAME": "Tester"},
            capture_output=True,
            encoding="utf-8",
            timeout=60,
        )
        assert (result.returncode != 0) == fails, (args, result.stdout, result.stderr)
        return result.stderr if fails else result.stdout

    def publish(data: str, expected: str, *flags: str) -> None:
        csv.write_text(data, encoding="utf-8")
        fdl("table", "add", "--replace", str(csv))
        assert f" as {expected}\n" in fdl("publish", *flags)
        release = json.loads(index.read_bytes())["resources"][-1]
        assert release["name"] == expected

    fdl("init")
    fdl("host", "add", "../site")
    fdl("publish", "--major", "--minor", fails=True)
    publish("id,cost\n1,10\n", "0.1.0", "--minor")
    first = json.loads(index.read_bytes())["resources"][0]["fdl:commit"]
    assert " as 0.1.0" in fdl("publish", first)
    # A lost version list must be detected even for an initial development release.
    saved = index.read_bytes()
    index.unlink()
    assert "fdl host repair" in fdl("publish", fails=True)
    index.write_bytes(saved)

    publish("id,cost\n2,10\n", "0.1.1")
    publish("id\n2\n", "0.2.0")
    assert "major" in fdl("diff", "0.1.1", "0.2.0")
    req = VersionReq.parse("^0.1.0")
    assert req.matches(Version.parse("0.1.1"))
    assert not req.matches(Version.parse("0.2.0"))
    publish("id,amount\n2,30\n", "0.3.0", "--minor")
    publish("id,amount\n2,40\n", "1.0.0", "--major")
    stable = index.read_bytes()
    assert "--dev" in fdl("publish", "--dev", fails=True)
    assert index.read_bytes() == stable
    publish("id\n3\n", "2.0.0", "--minor")
