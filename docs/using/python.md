---
title: Read with Python
description: Query pinned inputs in a new or existing DuckDB connection.
---

Use the [project with the calendar dependency](/using/install). A CLI installed with `uv tool install` lives in its own environment. Install `fdl-cli` in your project environment too. Set `FDL_REF` to the same commit SHA as in [Getting started](/introduction/quick-start).

```sh
uv venv --python 3.13
uv pip install "git+https://github.com/queria-io/fdl.git@${FDL_REF:?set FDL_REF}"
```

Save this as `report.py` and run it with the Python interpreter in your virtual environment.

```python
import fdl

with fdl.connect() as db:
    count = db.execute("SELECT count(*) FROM calendar.calendar.day").fetchone()
    print(count[0])  # 26663
```

```sh
.venv/bin/python report.py
```

`fdl.connect()` verifies and attaches locked inputs and opens your working tables for editing. If you already have a DuckDB connection, add only the inputs to keep the existing default catalog.

```python
import duckdb
import fdl

with duckdb.connect() as db:
    fdl.attach_inputs(db)
    print(db.sql("SELECT * FROM calendar.calendar.day LIMIT 3").fetchall())
```

Automatic attachment requires public HTTP(S) tables. Avoid aliases that collide with existing catalogs. See the [Python API](/reference/python) and [dbt setup](/creating/ducklake).
