"""Check the complete set before flattening the per-runner artifacts."""

import argparse
from email.parser import BytesParser
from pathlib import Path
import re
import shutil
import tomllib
from zipfile import ZipFile

from packaging.tags import parse_tag
from packaging.utils import parse_wheel_filename
from packaging.version import Version

PLATFORMS = {
    "ubuntu-latest": r"manylinux_2_17_x86_64|manylinux2014_x86_64",
    "ubuntu-24.04-arm": r"manylinux_2_17_aarch64|manylinux2014_aarch64",
    "macos-26-intel": r"macosx_\d+_\d+_x86_64",
    "macos-latest": r"macosx_\d+_\d+_arm64",
    "windows-latest": r"win_amd64",
}


def check(path: Path, runner: str, version: Version) -> None:
    name, wheel_version, build, tags = parse_wheel_filename(path.name)
    if (name, wheel_version, build) != ("fdl-cli", version, ()):
        raise ValueError(f"Unexpected release file: {path}")
    for tag in tags:
        if (tag.interpreter, tag.abi) != ("cp311", "abi3") or not re.fullmatch(
            PLATFORMS[runner], tag.platform
        ):
            raise ValueError(f"Unexpected tag for {runner}: {tag}")
    with ZipFile(path) as archive:
        directory = f"fdl_cli-{version}.dist-info"
        metadata = BytesParser().parsebytes(archive.read(f"{directory}/METADATA"))
        wheel = BytesParser().parsebytes(archive.read(f"{directory}/WHEEL"))
        if metadata["Name"] != name or metadata["Version"] != str(version):
            raise ValueError(f"Inconsistent package metadata: {path}")
        declared = {tag for raw in wheel.get_all("Tag", []) for tag in parse_tag(raw)}
        if declared != tags:
            raise ValueError(f"Inconsistent platform tags: {path}")
    print(f"Validated {path.name} ({path.stat().st_size} bytes)")


def stage(source: Path, dest: Path, version: Version) -> None:
    wheels = []
    for runner in PLATFORMS:
        files = list((source / f"wheel-{runner}").glob("*.whl"))
        if len(files) != 1:
            raise ValueError(f"Expected one wheel for {runner}, found {len(files)}")
        check(files[0], runner, version)
        wheels.extend(files)
    if set(source.rglob("*.whl")) != set(wheels):
        raise ValueError("Unexpected extra wheels")
    dest.mkdir()
    for path in wheels:
        shutil.copyfile(path, dest / path.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    stage(args.source, args.dest, Version(project["version"]))
