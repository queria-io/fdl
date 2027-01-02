"""Compare the project versions at both ends of a main push."""

import os
import subprocess
import tomllib
from pathlib import Path

from packaging.version import Version


def release_version(before: bytes, after: bytes) -> str:
    old = tomllib.loads(before.decode())["project"]["version"]
    new = tomllib.loads(after.decode())["project"]["version"]
    if old == new:
        return ""
    version = Version(new)
    if version <= Version(old) or str(version) != new or version.local:
        raise ValueError(f"Expected a higher public version, got {old} -> {new}")
    return new


if __name__ == "__main__":
    previous = subprocess.check_output(["git", "show", os.environ["BEFORE"] + ":pyproject.toml"])
    version = release_version(previous, Path("pyproject.toml").read_bytes())
    print(f"version={version}")
