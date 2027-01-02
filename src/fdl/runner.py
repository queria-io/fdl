"""Provide an offline build environment to one child command."""

from __future__ import annotations

import os
import subprocess

from fdl import ducklake, upstream
from fdl.disk import slashed
from fdl.errors import FdlError
from fdl.manifest import DEPENDENCIES, manifest_name
from fdl.project import Project


def run(project: Project, argv: list[str]) -> int:
    lock, paths = upstream.checked_lock_with_paths(project)
    pins = lock.get(DEPENDENCIES, {})
    target = ducklake.writable_catalog(project)
    # A nested invocation must not accidentally read pins from its caller.
    env = {
        key: value for key, value in os.environ.items()
        if not key.startswith("FDL_DEP_") or key.endswith("_TOKEN")
    }
    env["FDL_WORKING"] = slashed(target.path.resolve())
    env["FDL_DATA_PATH"] = slashed(target.data.resolve()).rstrip("/") + "/"
    for alias, pin in pins.items():
        key = "FDL_DEP_" + alias.upper()
        root, commit = pin["url"], pin["commit"]
        env[key] = f"{root}rest/{commit}"
        env[key + "_MANIFEST"] = root + paths.get(alias, manifest_name(commit))
        env[key + "_VERSION"] = pin["version"]

    target.path.parent.mkdir(parents=True, exist_ok=True)
    target.data.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(argv, cwd=project.root, env=env, check=False)
    except OSError as exc:
        raise FdlError(f"cannot run {argv[0]}: {exc}") from exc
    return result.returncode if result.returncode >= 0 else 128 - result.returncode
