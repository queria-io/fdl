"""Launch a matching DuckDB shell against the project's working catalog."""

from __future__ import annotations

from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from fdl.errors import FdlError
from fdl.project import Project


def _options(argv: list[str]) -> None:
    # FDL owns the database name and initialization file. Pass SQL literally.
    args = iter(argv)
    for arg in args:
        if arg in {"-cmd", "-c", "-f", "-s", "-separator", "-nullvalue"}:
            if next(args, None) is None:
                raise FdlError(f"{arg} requires an argument")
        elif arg not in {
            "-bail", "-batch", "-interactive", "-no-agent", "-no-stdin",
            "-header", "-noheader", "-box", "-column", "-csv", "-json",
            "-jsonlines", "-line", "-list", "-markdown", "-table",
        }:
            raise FdlError(f"unsupported DuckDB option {arg!r}; use -cmd, -c or -f")


def _environment() -> dict[str, str]:
    # Only the parent needs dependency credentials. Keep loopback traffic local.
    env = {
        k: v for k, v in os.environ.items()
        if k.upper() not in {"FDL_TOKEN", "FDL_CREDENTIALS_FILE"}
        and not (k.upper().startswith("FDL_DEP_") and k.upper().endswith("_TOKEN"))
    }
    bypass = env.get("no_proxy") or env.get("NO_PROXY")
    env["no_proxy"] = env["NO_PROXY"] = (bypass + "," if bypass else "") + "127.0.0.1"
    return env


def run(project: Project, argv: list[str]) -> int:
    import duckdb
    from fdl.connection import input_sql, work_sql

    _options(argv)
    required = duckdb.__version__
    path = shutil.which("duckdb")
    if path is None:
        raise FdlError(f"install DuckDB CLI {required} on PATH or use fdl sql")
    executable = str(Path(path).absolute())
    try:
        version = subprocess.run(
            [executable, "-version"], capture_output=True, text=True, timeout=10, env=_environment()
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FdlError(f"cannot check DuckDB CLI version: {exc}") from exc
    parts = version.stdout.split()
    if version.returncode or not parts or parts[0].removeprefix("v") != required:
        raise FdlError(f"DuckDB CLI must match Python DuckDB {required}; check duckdb -version")

    with ExitStack() as stack:
        statements = [*input_sql(project, stack), work_sql(project), "USE lake"]
        return _launch(project, executable, statements, argv)


def _launch(project: Project, executable: str, statements: list[str], argv: list[str]) -> int:
    if any("\n" in sql or "\r" in sql for sql in statements):
        raise FdlError("DuckDB shell initialization requires single-line paths and URLs")
    setup = ".bail on\n" + "".join(sql + ";\n" for sql in statements)
    if not any(arg in {"-c", "-f", "-s", "-bail"} for arg in argv):
        setup += ".bail off\n"
    with TemporaryDirectory(prefix="fdl-duckdb-") as directory:
        init = Path(directory) / "init.sql"
        init.write_text(setup, encoding="utf-8")
        try:
            result = subprocess.run(
                [executable, "-init", str(init), ":memory:", *argv], cwd=project.root, env=_environment()
            )
        except OSError as exc:
            raise FdlError(f"cannot launch DuckDB CLI: {exc}") from exc
    return result.returncode if result.returncode >= 0 else 128 - result.returncode
