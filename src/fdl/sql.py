"""Quoting helpers for DuckDB SQL."""

from __future__ import annotations

from pathlib import Path

from fdl.disk import slashed


def sql_string(value: str) -> str:
    """Quote a string literal for DuckDB SQL."""
    return "'" + value.replace("'", "''") + "'"


def sql_ident(value: str) -> str:
    """Quote an identifier for DuckDB SQL."""
    return '"' + value.replace('"', '""') + '"'


def sql_path(path: Path | str) -> str:
    """Quote a local filesystem path for DuckDB SQL."""
    return sql_string(slashed(path))
