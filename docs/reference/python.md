---
title: Python API
description: Open a project with fdl.connect or attach its verified inputs to an existing DuckDB connection.
---

Install `fdl-cli` in the Python environment that runs your program. A CLI installed in an isolated tool environment does not make `import fdl` available to other interpreters. See [Using packages from Python](/using/python) for a first query.

## fdl.connect

```python
fdl.connect(root: str | pathlib.Path = ".") -> duckdb.DuckDBPyConnection
```

Opens a new in-memory DuckDB connection, attaches the project's locked inputs, then selects the writable working catalog `lake`. Changes to tables in `lake` persist after the connection closes. Publishing remains a separate operation.

```python
import fdl

with fdl.connect() as db:
    print(db.execute("SELECT current_database()").fetchone())  # ('lake',)
```

The caller owns the returned connection. Use a context manager or call `close()`. If setup fails, FDL closes the new connection before propagating the error.

## fdl.attach_inputs

```python
fdl.attach_inputs(db: duckdb.DuckDBPyConnection, root: str | pathlib.Path = ".") -> None
```

Attaches verified inputs to the supplied connection. Its default database stays selected. The function neither opens a working catalog nor closes the connection. If an attachment fails, FDL attempts to detach only the catalogs added by this call.

```python
import duckdb
import fdl

with duckdb.connect() as db:
    fdl.attach_inputs(db)
    print(db.execute("SHOW DATABASES").fetchall())
```

## Resolution and errors

- `root` is a local directory containing the source `datapackage.json`. Relative paths start at the process working directory.
- Both functions check local declarations and verify locked releases online. Resolve missing or outdated pins with `fdl install` before connecting. File-only inputs are checked but create no SQL catalog.
- Both functions attach public HTTP(S) inputs through their Iceberg REST catalogs. They expose [authenticated inputs](/publishing/authentication) as read-only views on the same connection. Use trusted projects and SQL only. Keep connections separate for users with different access rights.
- FDL loads `httpfs` and `iceberg` for table inputs and `ducklake` for the working catalog. On first use, extension installation may require network access.
- Use `alias.schema.table` in SQL. The schema belongs to the published table and need not be `main`. Avoid existing catalog names and the reserved aliases `lake`, `memory`, `temp` and `system`.
- Project and pin validation errors raise `fdl.errors.FdlError`. Database and extension errors may propagate from DuckDB. The caller controls SQL transactions on the connection.
