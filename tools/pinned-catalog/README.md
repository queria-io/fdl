# Pinned catalog check

Run from this directory using the v2 CLI, Python 3.13 and Node.js 24. Install the DuckDB extensions for the interpreter that runs the test. The test uses a temporary dataset and a loopback server. It never uploads a dataset to an external host.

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

Local run with the development CLI reporting 2.0.0-rc.1, FDL JS 16e8857, DuckDB 2.0.1 and Icebird 0.10.10: both SQL readers returned the expected rows. The direct Icebird reader rejected the empty table with `No data manifest files found for current snapshot`. The check reports this specific limitation separately and requires SQL to return zero rows. It does not turn arbitrary errors into empty results. This tests the read boundary only. The CLI still uses its internal file list during publication.
