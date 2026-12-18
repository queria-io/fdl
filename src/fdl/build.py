"""Build small local datasets from rows of text using the normal FDL writer."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path
from tempfile import TemporaryDirectory

from . import catalog, layout, repo
from .stores import LocalStore
from .version import Version


def _names(keys: Iterable[str]) -> None:
    seen = set()
    for key in keys:
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", key):
            raise ValueError(f"Invalid table or column name: {key!r}")
        if key.lower() in seen:
            raise ValueError(f"Duplicate name: {key}")
        seen.add(key.lower())


def _object(pairs):
    _names(key for key, _ in pairs)
    return dict(pairs)


def read_json(stream) -> dict:
    """Keep JSON parsers from silently discarding duplicate table or column names."""
    return json.load(stream, object_pairs_hook=_object)


def _validate(tables: dict) -> None:
    if not isinstance(tables, dict) or not tables:
        raise ValueError("Expected a nonempty object of tables")
    _names(tables)
    for name, rows in tables.items():
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"{name}: expected a nonempty list of rows")
        for i, row in enumerate(rows):
            if not isinstance(row, dict) or not row or row.keys() != rows[0].keys():
                raise ValueError(f"{name}[{i}]: expected the same nonempty set of columns")
            if i == 0:
                _names(row)
            if not all(isinstance(value, str) for value in row.values()):
                raise ValueError(f"{name}[{i}]: expected string values")


def write_tables(
    root: Path | str,
    tables: dict[str, list[dict[str, str]]],
    *,
    author: dict,
    message: str,
) -> Version:
    """Replace the named main tables together in a local folder, returning its version.

    Other tables remain. Reuse the parent if the contents did not change.
    Use a dedicated folder and one writer at a time, as for LocalStore.
    """
    import duckdb

    _validate(tables)
    if "://" in str(root):
        raise ValueError("Expected a local folder")
    root = Path(root).resolve()
    store = LocalStore(root)
    # Stage new files so unchanged builds leave no unreferenced Parquet files.
    store.writes_data_files = False
    if not (root / layout.CONFIG).exists():
        if root.exists() and any(root.iterdir()):
            raise ValueError("Expected an empty folder or an FDL dataset")
        repo.init(store)
    with TemporaryDirectory() as tmp:
        work = Path(tmp) / "work.sqlite"
        data = Path(tmp) / "data"
        parent = repo.clone(store, work, local_data=data)
        facts = repo.declarations(store, parent) if parent else None
        data_path = data.as_posix() + "/"
        with duckdb.connect() as db:
            for statement in catalog.attach_sql(work, alias="lake", data_path=data_path):
                if statement:
                    db.execute(statement)
            for name, rows in tables.items():
                schema = ", ".join(f'"{key}" VARCHAR' for key in rows[0])
                db.execute(
                    f'CREATE OR REPLACE TABLE lake.main."{name}" AS '
                    f'SELECT unnest(?::STRUCT({schema})[], recursive := true)',
                    [rows],
                )
            db.execute("DETACH lake")
        try:
            version = repo.commit(
                work, Path(tmp), parent=parent, data_path=repo.data_url(store),
                working_data=data_path, author=author, message=message,
                facts=facts.declared() if facts else None, inherited=facts, allow_empty=False,
            )
        except repo.NothingToCommit as exc:
            return exc.parent
        repo.push(store, Path(tmp) / version.id, version, local_data=data)
        return version
