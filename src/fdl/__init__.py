"""FDL CLI: distribute datasets from static file hosts as Apache Iceberg tables."""

from __future__ import annotations

from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import duckdb

__version__ = version("fdl-cli")


def connect(root: str | Path = ".") -> duckdb.DuckDBPyConnection:
    """Open DuckDB with the project's working DuckLake and locked Iceberg inputs."""
    from fdl.connection import connect as open_project

    return open_project(root)


def attach_inputs(db: duckdb.DuckDBPyConnection, root: str | Path = ".") -> None:
    """Attach locked Iceberg inputs without changing the connection's default catalog."""
    from fdl.connection import attach_inputs as attach

    attach(db, root)
