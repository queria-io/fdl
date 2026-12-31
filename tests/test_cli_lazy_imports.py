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
