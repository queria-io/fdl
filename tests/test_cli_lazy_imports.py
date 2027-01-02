"""Check imports in fresh interpreters, independent of pytest collection."""
import subprocess
import sys

import pytest


@pytest.mark.parametrize("args", [["--help"], ["--version"], ["init", "--name", "test"]])
def test_light_commands_skip_data_dependencies(tmp_path, args):
    code = """
import sys
from fdl.cli import main
try:
    main(sys.argv[1:])
except SystemExit as exc:
    assert exc.code == 0
loaded = {"boto3", "duckdb", "pyarrow", "httpx", "jsonschema"} & sys.modules.keys()
assert not loaded, loaded
"""
    subprocess.run([sys.executable, "-c", code, *args], cwd=tmp_path, check=True)


def test_version_is_resolved_only_when_requested(monkeypatch, capsys):
    import importlib.metadata
    import fdl
    from fdl.cli import main

    lookups = []

    def version(name):
        lookups.append(name)
        return "1.2.3"

    monkeypatch.setattr(importlib.metadata, "version", version)
    with pytest.raises(SystemExit) as exited:
        main(["--help"])
    assert exited.value.code == 0
    assert not lookups
    capsys.readouterr()
    for flag in ("--version", "-V"):
        with pytest.raises(SystemExit) as exited:
            main([flag])
        assert exited.value.code == 0
        assert capsys.readouterr().out == "fdl 1.2.3\n"
    assert fdl.__version__ == "1.2.3"
    assert set(lookups) == {"fdl-cli"}
