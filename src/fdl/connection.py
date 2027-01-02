"""Attach verified inputs to DuckDB and open a project's editable DuckLake."""
from __future__ import annotations

from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from fdl import ducklake, upstream
from fdl.disk import slashed
from fdl.errors import FdlError
from fdl.manifest import DEPENDENCIES
from fdl.project import Project
from fdl.sql import sql_ident, sql_string

if TYPE_CHECKING:
    import duckdb


RESERVED_CATALOGS = frozenset({"lake", "memory", "temp", "system"})


def _inputs(project: Project) -> dict[str, str]:
    lock, paths = upstream.checked_lock_with_paths(project)
    pins = lock.get(DEPENDENCIES, {})
    statements = {}
    for name, pin in pins.items():
        endpoint = upstream.verify_locked(name, pin, expected_path=paths.get(name))
        if endpoint is None:  # The package contains only documents or dependencies.
            continue
        if name in RESERVED_CATALOGS:
            raise FdlError(f"rename dependency {name} with --name {name}_data to avoid a DuckDB catalog conflict")
        if not endpoint.startswith(("https://", "http://")):
            raise FdlError(f"{name} needs an HTTP Iceberg catalog")
        statements[name] = (
            f"ATTACH 'x' AS {sql_ident(name)} (TYPE iceberg, URI {sql_string(endpoint)}, "
            "AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none')"
        )
    return statements


def input_sql(project: Project) -> list[str]:
    return list(_inputs(project).values())


def catalog_sql(catalog: ducklake.Catalog) -> str:
    catalog.path.parent.mkdir(parents=True, exist_ok=True)
    catalog.data.mkdir(parents=True, exist_ok=True)
    return (
        f"ATTACH {sql_string('ducklake:' + slashed(catalog.path.resolve()))} AS lake "
        f"(DATA_PATH {sql_string(slashed(catalog.data.resolve()) + '/')}, "
        "OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0)"
    )


def work_sql(project: Project) -> str:
    return catalog_sql(ducklake.writable_catalog(project))


def attach_inputs(db: duckdb.DuckDBPyConnection, root: str | Path = ".") -> None:
    """Attach the project's locked public Iceberg catalogs to an existing connection."""
    from fdl import profile

    statements = _inputs(Project.open(Path(root).resolve()))
    if not statements:
        return
    profile.load(db, "httpfs")
    profile.load(db, "iceberg")
    added = []
    try:
        for name, statement in statements.items():
            db.execute(statement)
            added.append(name)
    except BaseException:
        # Do not detach catalogs that belonged to the caller.
        for name in reversed(added):
            with suppress(Exception):
                db.execute(f"DETACH {sql_ident(name)}")
        raise


def connect(root: str | Path = ".") -> duckdb.DuckDBPyConnection:
    """Open a DuckDB session with verified inputs and DuckLake as the default catalog."""
    import duckdb
    from fdl import profile

    project = Project.open(Path(root).resolve())
    db = duckdb.connect()
    try:
        attach_inputs(db, project.root)
        profile.load(db, "ducklake")
        db.execute(work_sql(project))
        db.execute("USE lake")
        return db
    except BaseException:
        db.close()
        raise
