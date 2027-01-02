"""Attach verified inputs to DuckDB and open a project's editable DuckLake."""
from __future__ import annotations

from contextlib import ExitStack, suppress
from pathlib import Path
from typing import TYPE_CHECKING

from fdl import ducklake, http_auth, upstream
from fdl.disk import slashed
from fdl.errors import FdlError
from fdl.manifest import DEPENDENCIES
from fdl.project import Project
from fdl.sql import sql_ident, sql_string

if TYPE_CHECKING:
    import duckdb
    from fdl.private_input import PrivateInput


RESERVED_CATALOGS = frozenset({"lake", "memory", "temp", "system"})


def _inputs(project: Project, *, shell: ExitStack | None = None) -> dict[str, str | PrivateInput]:
    register = None
    lock, paths = upstream.checked_lock_with_paths(project)
    pins = lock.get(DEPENDENCIES, {})
    statements: dict[str, str | PrivateInput] = {}
    for name, pin in pins.items():
        endpoint, descriptor = upstream.verified_input(name, pin, expected_path=paths.get(name))
        if endpoint is None:  # The package contains only documents or dependencies.
            continue
        if name in RESERVED_CATALOGS:
            raise FdlError(f"rename dependency {name} with --name {name}_data to avoid a DuckDB catalog conflict")
        if not endpoint.startswith(("https://", "http://")):
            raise FdlError(f"{name} needs an HTTP Iceberg catalog")
        if http_auth.has_input_credentials(pin["url"], name):
            if shell is not None and register is None:
                from fdl.shell_files import serve_ranges
                register = shell.enter_context(serve_ranges())
            from fdl.private_input import PrivateInput
            private = PrivateInput(name, pin["url"], descriptor, register)
            if shell is not None:
                shell.callback(private.tmp.cleanup)
            statements[name] = private
            continue
        statements[name] = (
            f"ATTACH 'x' AS {sql_ident(name)} (TYPE iceberg, URI {sql_string(endpoint)}, "
            "AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none')"
        )
    return statements


def input_sql(project: Project, stack: ExitStack) -> list[str]:
    statements = []
    for name, source in _inputs(project, shell=stack).items():
        if isinstance(source, str):
            statements.append(source)
        else:
            statements.append(f"ATTACH ':memory:' AS {sql_ident(name)}")
            statements.extend(source.view_sql())
    return statements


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
    """Attach the project's locked Iceberg inputs to an existing connection."""
    from fdl import profile

    statements = _inputs(Project.open(Path(root).resolve()))
    if not statements:
        return
    profile.load(db, "httpfs")
    profile.load(db, "iceberg")
    added = []
    registered = []
    try:
        for name, statement in statements.items():
            if isinstance(statement, str):
                db.execute(statement)
                added.append(name)
            else:
                db.execute(f"ATTACH ':memory:' AS {sql_ident(name)}")
                added.append(name)
                db.register_filesystem(statement)
                registered.append(statement.protocol)
                for sql in statement.view_sql():
                    db.execute(sql)
    except BaseException:
        # Do not detach catalogs that belonged to the caller.
        for name in reversed(added):
            with suppress(Exception):
                db.execute(f"DETACH {sql_ident(name)}")
        for protocol in registered:
            with suppress(Exception):
                db.unregister_filesystem(protocol)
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
