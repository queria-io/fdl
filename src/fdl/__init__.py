"""FDL CLI: distribute datasets from static file hosts as Apache Iceberg tables."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import duckdb


def __getattr__(name: str) -> str:
    if name == "__version__":
        from importlib.metadata import version

        return version("fdl-cli")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def connect(root: str | Path = ".") -> duckdb.DuckDBPyConnection:
    """Open DuckDB with the project's working DuckLake and locked Iceberg inputs."""
    from fdl.connection import connect as open_project

    return open_project(root)


def attach_inputs(db: duckdb.DuckDBPyConnection, root: str | Path = ".") -> None:
    """Attach locked Iceberg inputs without changing the connection's default catalog."""
    from fdl.connection import attach_inputs as attach

    attach(db, root)
