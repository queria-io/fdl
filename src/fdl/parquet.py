"""Read Parquet metadata without scanning data pages."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import duckdb

from fdl.errors import FdlError


def top_level_leaves(schema: list[dict[str, Any]]) -> Iterator[tuple[int, dict[str, Any]]]:
    """Parquet schema is pre-order. Column IDs count leaves, including nested ones."""
    remaining = 0
    index = 0
    for field in schema[1:]:
        children = field["num_children"] or 0
        if not children:
            if not remaining and field["repetition_type"] != "REPEATED":
                yield index, field
            index += 1
        remaining = max(remaining - 1, 0) + children


def top_level(schema: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """The columns of the file, nested ones as a whole."""
    remaining = 0
    for field in schema[1:]:
        if not remaining:
            yield field
        remaining = max(remaining - 1, 0) + (field["num_children"] or 0)


def open_reader() -> duckdb.DuckDBPyConnection:
    import duckdb

    db = duckdb.connect(config={"threads": 1})
    db.execute("SET TimeZone='UTC'")
    return db


def metadata(
    path: Path, db: duckdb.DuckDBPyConnection | None = None
) -> tuple[int, int, list[dict[str, Any]], list[tuple]]:
    if db is None:
        with open_reader() as reader:
            return metadata(path, reader)

    # Fetch the footer once. Project only the fields needed per column chunk.
    result = db.execute("""
        SELECT parquet_file_metadata[1].num_rows,
               parquet_file_metadata[1].num_row_groups, parquet_schema,
               list_transform(parquet_metadata, lambda c: row(
                   c.column_id, c.row_group_id, c.row_group_num_rows,
                   c.stats_null_count, c.stats_min_value, c.stats_max_value,
                   c.min_is_exact, c.max_is_exact))
        FROM parquet_full_metadata(?)
        WHERE len(parquet_file_metadata) = 1
    """, [str(path.absolute())]).fetchone()
    if not result:
        raise FdlError(f"expected a single Parquet file: {path}")
    return result
