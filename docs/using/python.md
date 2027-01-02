---
title: Read with Python
description: Query pinned inputs in a new or existing DuckDB connection.
---

Use the [project with the calendar dependency](/using/install). A CLI installed with `uv tool install` lives in its own environment. Install the same version in your project environment.

```sh
uv venv --python 3.13
uv pip install 'fdl-cli==0.56.0'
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

Avoid aliases that collide with existing catalogs. See the [Python API](/reference/python) and [dbt setup](/creating/ducklake).

## Query a private table

Follow the [authentication guide](/publishing/authentication) to install `shop`. Make `FDL_DEP_SHOP_TOKEN` or the matching URL credentials available to Python too. Install a build of `fdl-cli` with direct private reads in your Python environment. The public example above pins 0.56.0, which lacks this feature.

```python
import fdl

with fdl.connect() as db:
    print(db.execute("SELECT sum(amount) FROM shop.main.sales").fetchone())
```

With `fdl.attach_inputs(db)`, run the same SQL on the connection you passed in. Private tables appear as read-only views. Keep credentials out of SQL.
