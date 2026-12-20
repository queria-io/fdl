# fdl (v2)

A Rust implementation of FDL v2, built from [the design](../../design/overview.md). It distributes a dataset from any place that serves static files, and standard Apache Iceberg readers can query it over HTTP.

This crate is not released yet. The Python CLI at the repository root is the current FDL.

## Commands

| Command | Role |
| --- | --- |
| `fdl init` | Create datapackage.json, README.md and .gitignore |
| `fdl add FILE [--name NAME]` | Import a CSV, JSON or Parquet file as a table |
| `fdl commit` | Freeze the dataset into an immutable commit |
| `fdl push [--to HOST] [COMMIT]` | Copy a commit to a host and write its Iceberg metadata |
| `fdl publish [--to HOST] [--minor \| --major] [COMMIT]` | Give a pushed commit a version and make it the latest |

## Try it

```sh
cargo build
fdl=target/debug/fdl
$fdl -C shop init
$fdl -C shop add sales.csv
```

Add a host to `shop/datapackage.json`. `url` is where the files will be served and `dir` is where FDL writes them:

```json
"fdl:publish": { "local": { "url": "http://localhost:8000/", "dir": "../site" } }
```

```sh
$fdl -C shop commit
$fdl -C shop push
$fdl -C shop publish
npx http-server site -p 8000 --cors
```

The version list is at `http://localhost:8000/datapackage.json`. Each table can be read with DuckDB:

```sql
INSTALL iceberg; LOAD iceberg;
SELECT * FROM iceberg_scan('http://localhost:8000/commits/<commit>/catalog/sales/metadata/v1.metadata.json');
```

## Not implemented yet

Profiles and `_meta`, per-table description files, `check`, `preview`, `diff`, reading from DuckLake catalogs, delete files, object storage hosts and the registry ping.
