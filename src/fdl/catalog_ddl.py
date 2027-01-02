"""Compare live SQL definitions from the writer's DuckLake catalogs."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from fdl import disk, fetch, manifest
from fdl.diff import Change, Level
from fdl.errors import FdlError
from fdl.host import Host
from fdl.project import Project
from fdl.sql import sql_path

Definitions = dict[tuple[str, str, str], list[tuple[Any, ...]]]


def read(path: Path) -> Definitions:
    """Read definitions as data. Exclude allocated IDs, timestamps and discarded revisions."""
    import duckdb

    result: Definitions = {}
    try:
        with duckdb.connect() as db:
            db.execute(f"ATTACH {sql_path(path)} AS m (READ_ONLY)")
            db.execute("SET enable_external_access=false")
            rows = db.execute("""
                SELECT s.schema_name, v.view_name, v.dialect, v.sql, v.column_aliases
                FROM m.ducklake_view v JOIN m.ducklake_schema s USING (schema_id)
                WHERE s.end_snapshot IS NULL AND v.end_snapshot IS NULL
                  AND s.schema_name <> '_tabledoc'
            """).fetchall()
            for schema, name, *body in rows:
                result[("view", schema, name)] = [tuple(body)]
            if db.execute("""
                SELECT 1 FROM duckdb_tables()
                WHERE database_name='m' AND table_name='ducklake_macro'
            """).fetchone():
                rows = db.execute("""
                    SELECT s.schema_name, f.macro_name, i.type, i.dialect, i.sql, p.parameter_name,
                           p.parameter_type, p.default_value, p.default_value_type
                    FROM m.ducklake_macro f JOIN m.ducklake_schema s USING (schema_id)
                    JOIN m.ducklake_macro_impl i USING (macro_id)
                    LEFT JOIN m.ducklake_macro_parameters p USING (macro_id, impl_id)
                    WHERE s.end_snapshot IS NULL AND f.end_snapshot IS NULL
                      AND s.schema_name <> '_tabledoc'
                    ORDER BY i.impl_id, p.column_id
                """).fetchall()
                for schema, name, *body in rows:
                    result.setdefault(("macro", schema, name), []).append(tuple(body))
    except duckdb.Error as exc:
        raise FdlError(f"cannot inspect DuckLake definitions in {path.name}") from exc
    return result


def frozen(project: Project, snapshot: manifest.Snapshot, host: Host | None) -> Definitions:
    entry = manifest.catalog_file(snapshot.descriptor)
    if entry is None:
        return {}
    path = fetch.local(project, entry.path)
    if path.is_file():
        if entry.hash != f"sha256:{disk.sha256_file(path)}":
            raise FdlError(f"cannot compare DuckLake definitions: SHA-256 mismatch for {entry.path}")
        return read(path)
    obj = host.store.read(entry.path) if host else None
    if obj is None:
        raise FdlError(f"cannot compare DuckLake definitions: missing {entry.path}")
    if entry.hash != f"sha256:{disk.sha256_bytes(obj.bytes)}":
        raise FdlError(f"cannot compare DuckLake definitions: SHA-256 mismatch for {entry.path}")
    with TemporaryDirectory() as tmp:
        copy = Path(tmp) / "catalog.db"
        copy.write_bytes(obj.bytes)
        return read(copy)


def changes(before: Definitions, after: Definitions) -> list[Change]:
    result = []
    for key in sorted(before.keys() | after.keys()):
        if before.get(key) == after.get(key):
            continue
        kind, schema, name = key
        action = "added" if key not in before else "removed" if key not in after else "changed"
        result.append(Change(Level.PATCH, f"{schema}.{name}", f"{kind} {action}"))
    return result
