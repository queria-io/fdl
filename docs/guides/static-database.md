---
title: Build and share a static database
description: Import postal codes from CSV, inspect the result, and use a fixed release in another project.
---

You will build a directory of towns and install it in a second project. Use a POSIX shell and Python with pip. Only the optional upload needs storage credentials.

## Create the database

```sh
pip install fdl-cli
fdl init places
cd places
mkdir -p data
cat > data/places.csv <<'CSV'
postal_code,town
0012345,East
0012345,West
CSV
fdl add data/places.csv --table main.places --type postal_code=string
fdl build
```

`fdl add` records the input and column types in `fdl.toml`. Check the types before building a larger file. A numeric postal code would lose its leading zeros. Both rows are valid because the code identifies an area with more than one town.

```toml
[package]
name = "places"
version = "1.0.0"

[[tables]]
name = "main.places"
source = "data/places.csv"
format = "csv"

[tables.columns]
postal_code = "string"
town = "string"
```

## Inspect the result

```sh
fdl sql "SELECT town FROM main.places WHERE postal_code = '0012345' ORDER BY town"
```

```text
town
East
West
```

The result contains `East` followed by `West`. Run `fdl preview` and open the local URL it prints to inspect the column types and browse the rows. Stop it with Ctrl+C before continuing.

## Read with DuckDB

Copy the entire `dist/` directory, keeping these two files together:

```text
dist/
├── datapackage.json
└── places.parquet
```

Install `duckdb` with `python -m pip install duckdb`. Run this Python code in the directory containing `dist/`. It checks the small file against your own trusted descriptor before reading it. The digest detects a changed file. It cannot authenticate a descriptor supplied by someone else.

```python
import hashlib
import json
from pathlib import Path

import duckdb

root = Path("dist")
package = json.loads((root / "datapackage.json").read_bytes())
table, = package["resources"]
if table["name"] != "main.places" or table["path"] != "places.parquet":
    raise ValueError("Unexpected table")
path = root / table["path"]
if "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest() != table["hash"]:
    raise ValueError("File digest mismatch")

with duckdb.connect() as db:
    rows = db.execute(
        "SELECT town FROM read_parquet(?) WHERE postal_code = ? ORDER BY town",
        [str(path), "0012345"],
    ).fetchall()
    print(rows)
```

You should see `[('East',), ('West',)]`. No project files, registry or running preview are involved in the query.

## Upload a release

Skip this step for local use. Replace the example bucket with a destination you control.

```sh
fdl push s3://my-bucket/places/
```

The descriptor is now at `s3://my-bucket/places/1.0.0/datapackage.json`. To serve it over HTTPS, expose the release directory through a static host. Keep the file paths relative to the descriptor. For cross-origin browser clients, configure CORS for the reader origin. Enable HTTP Range for clients that retrieve parts of a file. A full scan may still download the entire table.

## Pin a local dependency

From the parent directory of `places/`, run:

```sh
fdl init directory
cd directory
fdl install ../places/dist/datapackage.json --as places
fdl sql "SELECT count(*) FROM places.main.places WHERE postal_code = '0012345'"
```

The result is `2`. Keep `datapackage.lock` with the consumer's project. FDL stores the installed local release under `.fdl/`. Keep that copy or a reachable immutable release if you need to reproduce the query later.

## Correct the source

In `places/data/places.csv`, replace `East` with `East Park`. Set `package.version` in `places/fdl.toml` to `"1.0.1"` and run `fdl build` inside `places/`. If you uploaded the first release, push the new one to the same prefix.

In `directory/`, query `SELECT town FROM places.main.places ORDER BY town`. You still get `East` and `West`. Select the new release explicitly:

```sh
fdl update places --from ../places/dist/datapackage.json
```

The same query now returns `East Park` and `West`. If verification fails, the old lock stays in effect. If the old file is missing, restore the exact release identified in the lock. See the [project specification](/spec/projects) for the file and error rules.
