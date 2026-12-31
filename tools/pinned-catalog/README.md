# Pinned catalog check

Run from this directory using a CLI that publishes tables without file lists, Python 3.13 and Node.js 24. Install the DuckDB extensions for the interpreter that runs the test. The test uses a temporary dataset and a loopback server. It never uploads a dataset to an external host.

```sh
npm install --prefix . --no-save --package-lock=false --ignore-scripts icebird@0.10.10
uv run --no-project --with duckdb==2.0.1 python -c "import duckdb; duckdb.sql('INSTALL ducklake; INSTALL httpfs; INSTALL iceberg')"
uv run --no-project --with duckdb==2.0.1 python check.py /path/to/fdl
```

Set `FDL_JS` to the absolute path of a built FDL JS `dist/index.js` to check that a fresh resolution sees each release. Without it, the script derives the URL directly from each commit.

| Table | First release | Second release |
|---|---|---|
| ordinary | 1 | 2 |
| blank | no rows, n INTEGER | no rows, n INTEGER |
| filtered | 1, 3 | 1 |

The first read precedes the second release. After the update the script hides all FDL descriptions and version records. Both pinned catalogs must still return their expected rows and schema. Finally it removes the first filtered table's REST response while leaving the data files in place. A reader must reject the missing table.

## Upgrade from 0.51.0

Use an absolute path for the candidate executable. The example installs the released CLI into a temporary uv environment. The test uses only commands and files, so the candidate can be implemented in any language.

```sh
uv run --no-project --python 3.13 --with fdl-cli==0.51.0 --with duckdb==2.0.1 python check.py /path/to/candidate/fdl --previous-cli fdl
```

The first writer publishes the three tables with legacy file inventories. The candidate repeats the push and publication of that commit, then publishes a second snapshot without table paths or inventories. The original descriptor must stay byte-for-byte identical throughout. The same catalog checks apply to both snapshots. Without `--previous-cli`, the candidate publishes both snapshots.

Icebird 0.10.10 can report `No data manifest files found for current snapshot` when `icebergRead` opens the empty table. The check reports this specific limitation separately and requires SQL to return zero rows. Other read errors fail the test.

Both runs also restore the first publication from its descriptor alone. They check an unchanged commit with `--to default`, repeat the push and publication, and verify that the original bytes survive. Only a descriptor without file lists requires a rebuilt local Iceberg catalog.
