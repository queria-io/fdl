"""Launch a matching DuckDB shell against the project's working catalog."""

from __future__ import annotations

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
            [executable, "-version"], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FdlError(f"cannot check DuckDB CLI version: {exc}") from exc
    parts = version.stdout.split()
    if version.returncode or not parts or parts[0].removeprefix("v") != required:
        raise FdlError(f"DuckDB CLI must match Python DuckDB {required}; check duckdb -version")

    statements = [*input_sql(project), work_sql(project), "USE lake"]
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
                [executable, "-init", str(init), ":memory:", *argv], cwd=project.root
            )
        except OSError as exc:
            raise FdlError(f"cannot launch DuckDB CLI: {exc}") from exc
    return result.returncode if result.returncode >= 0 else 128 - result.returncode
