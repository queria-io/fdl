# Pinned catalog check

Run from this directory using a CLI that publishes tables without file lists, Python 3.13 and Node.js 24. Install the DuckDB extensions for the interpreter that runs the test. The test uses a temporary dataset and a loopback server. It never uploads a dataset to an external host.

```sh
npm install --prefix . --no-save --package-lock=false --ignore-scripts icebird@0.10.10 @queria-io/fdl@0.41.0
export FDL_JS="$PWD/node_modules/@queria-io/fdl/dist/index.js"
uv run python -c "import duckdb; duckdb.sql('INSTALL ducklake; INSTALL httpfs; INSTALL iceberg')"
uv run python check.py /path/to/fdl
```

CI uses the published FDL JS package above. Set `FDL_JS` to the absolute path of another build’s `dist/index.js` to check that a fresh resolution sees each release and SQL on both pinned versions respects deleted rows. The script always compares the JSON from `fdl url` with the expected commit, pinned descriptor and catalog.

| Table | First release | Second release |
|---|---|---|
| ordinary | 1 | 2 |
| blank | no rows, n INTEGER | no rows, n INTEGER |
| filtered | 1, 3 | 1 |

The first read precedes the second release. After the update the script hides all FDL descriptions and version records. Both pinned catalogs must still return their expected rows and schema. Finally it removes the first filtered table's REST response while leaving the data files in place. A reader must reject the missing table.
