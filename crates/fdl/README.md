# fdl (v2)

A Rust implementation of FDL v2. It distributes a dataset from any place that serves static files, and standard Apache Iceberg readers can query it over HTTP.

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
SELECT * FROM iceberg_scan('http://localhost:8000/catalog/<commit>/sales/metadata/v1.metadata.json');
```

## DuckLake catalogs

A dataset built with DuckLake can be committed as it is. Point `fdl:ducklake` at the catalog database and say where DuckLake's data path is on the host:

```json
"fdl:ducklake": { "catalog": "metadata.db", "path": "tables/" }
```

`fdl commit` reads the latest snapshot of the catalog and makes one resource per table, named `<schema>.<table>`. Commit manifests list data files only in `fdl:files`; resources have no `path`. The data files are referenced where DuckLake wrote them, so they must already be on the host or in the dataset directory. `fdl push` turns DuckLake delete files into Iceberg deletion vectors in one Puffin file per table.

JSON columns are distributed as strings and geometry columns as WKB binary, because the Iceberg library has no geometry type yet. Lists of primitive values become Iceberg lists. Inlined data, other nested columns and partition specs are not read yet; partitioned tables are written as unpartitioned Iceberg tables.

## Not implemented yet

Profiles and `_meta`, per-table description files, `check`, `preview`, `diff`, object storage hosts and the registry ping.
