"""Keep the interactive and batch shells pinned to the same DuckDB and project."""

from pathlib import Path
import shutil
import subprocess

import duckdb
import pytest

from fdl import shell
from fdl.errors import FdlError
from fdl.project import Project
from test_lifecycle_full import fdl


def test_shell_requires_matching_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = Project(tmp_path)
    monkeypatch.setattr(shutil, "which", lambda _: None)
    with pytest.raises(FdlError, match="install DuckDB CLI"):
        shell.run(project, [])
    monkeypatch.setattr(shutil, "which", lambda _: "duckdb")

    def wrong_version(args, **kwargs):
        assert args[1:] == ["-version"]
        return subprocess.CompletedProcess(args, 0, stdout="v0.0.1 other")

    monkeypatch.setattr(subprocess, "run", wrong_version)
    with pytest.raises(FdlError, match="must match"):
        shell.run(project, [])
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("args", [["user.db"], ["-init", "other.sql"], ["-no-init"], ["-f"]])
def test_shell_rejects_overrides(tmp_path: Path, args: list[str]) -> None:
    with pytest.raises(FdlError, match="unsupported|requires"):
        shell.run(Project(tmp_path), args)


def test_shell_script_order_cleanup_and_exit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fdl import connection

    project = Project(tmp_path)
    options = ["-cmd", "SELECT 'a ; *'", "-json", "-f", "my script.sql"]
    init_files = []
    monkeypatch.setattr(shutil, "which", lambda _: "duckdb")
    monkeypatch.setattr(connection, "input_sql", lambda _: ["ATTACH 'x' AS source"])
    monkeypatch.setattr(connection, "work_sql", lambda _: "ATTACH 'y' AS lake")

    def invoke(args, **kwargs):
        if args[1] == "-version":
            return subprocess.CompletedProcess(args, 0, stdout=f"v{duckdb.__version__} build")
        assert args[1] == "-init"
        assert args[3:] == [":memory:", *options]
        assert kwargs == {"cwd": tmp_path}
        init = Path(args[2])
        init_files.append(init)
        assert init.read_text(encoding="utf-8").splitlines() == [
            ".bail on", "ATTACH 'x' AS source;", "ATTACH 'y' AS lake;", "USE lake;"
        ]
        return subprocess.CompletedProcess(args, 23)

    monkeypatch.setattr(subprocess, "run", invoke)
    assert shell.run(project, options) == 23
    assert len(init_files) == 1 and not init_files[0].parent.exists()


def test_duckdb_batch_and_stdin(tmp_path: Path) -> None:
    cli = shutil.which("duckdb")
    if not cli:
        pytest.skip("DuckDB CLI not installed")
    version = subprocess.run([cli, "-version"], capture_output=True, text=True)
    if version.stdout.split()[:1] != ["v" + duckdb.__version__]:
        pytest.skip("DuckDB CLI does not match Python")
    root = tmp_path / "project with spaces"
    fdl(root, ["init", "--name", "shop"])
    (root / "build.sql").write_text("CREATE TABLE output AS SELECT * FROM seed;", encoding="utf-8")
    fdl(root, ["duckdb", "--", "-cmd", "CREATE TEMP TABLE seed AS SELECT 42 AS n", "-f", "build.sql"])
    out = fdl(root, ["duckdb", "--", "-list", "-noheader", "-c", "SELECT n FROM output"])
    assert out.strip() == "42"
    from test_lifecycle_full import FDL_BIN
    result = subprocess.run(
        [FDL_BIN, "-C", str(root), "duckdb", "--", "-list", "-noheader"],
        input="SELECT current_database();\n", text=True, capture_output=True, check=True,
    )
    assert result.stdout.strip() == "lake"
