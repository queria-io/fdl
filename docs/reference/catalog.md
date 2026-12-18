---
title: Dataset catalog
---

This viewer shows tables in one dataset. To find published datasets, browse the [registry](/concepts/registries) catalog.

The catalog is a browser interface to a saved commit or [dataset release](/spec/). It lets readers explore tables, inspect columns, run SQL and download data. A [registry](/concepts/registries) helps people find releases by name. The catalog can open a release without a registry.

## What the catalog opens

| Entry point | Tables available in SQL | Where the data lives |
| --- | --- | --- |
| `fdl preview` | Selected commit (defaulting to the current commit) and installed dependencies | Saved commit and locked references |
| `fdl export --site` | Exported release only | Bundled under `site/dataset/` |
| `fdl export --site --from URL` | Referenced release only | Original host, with the descriptor URL and digest pinned |

The local preview also works with installed dependencies alone. Export writes files locally. To share them, follow the [hosting guide](/guides/site). The exported site works with the preview stopped.

## Browse tables and columns

The first screen shows the dataset name, commit ID (version for a release) and table list. Readers can open the distribution copy of `datapackage.json` from this screen and copy its URL when hosted. Show the description, sources and licenses when supplied, including any terms specific to a table.

Select a table to see its qualified name, description and columns in schema order. Show each column’s name, type and any description or declared constraints. The catalog reads this information from the descriptor without loading a SQL engine or scanning data files.

Show [statistics and sample rows](/reference/profiles) only for the selected release. Label estimates and distinguish missing counts from zero. If a profile is missing, omit the unavailable information. Never start a full scan just to fill a gap. Filtering table names does not search the contents of rows.

## Browse rows without SQL

Select columns, filter rows and page through the results. The catalog uses the same bundled FDL.js and Icebird libraries for browsing rows, downloading CSV files and running SQL.

Some filters require scanning the entire table even if few rows match. Use the SQL editor to sort the full table or join multiple tables.

## Query the release

In both local preview and the exported site, FDL.js resolves table names and Icebird runs the query in the browser. No SQL server or separate installation is required.

```sql
SELECT product, units, revenue
FROM main.sales
ORDER BY revenue DESC
```

`main.sales` identifies a table in this release’s `datapackage.json`. Local preview also accepts an [installed dependency alias](/guides/dependencies), as in `geo.main.places`. Neither form requires quotes around the entire name. Unregistered names fail.

The editor supports Icebird’s SQL syntax and functions. Unsupported queries return an error. The catalog has no DuckDB-Wasm option. For DuckDB-specific features, [open the same release in native DuckDB](/integrations/duckdb).

Results show column names, types and rows. Distinguish an empty result from an error. Readers can cancel a query, edit the SQL and run it again. If the display limits rows, show that the result is partial. A display limit does not limit network traffic.

The editor accepts queries over the exposed tables, including joins and aggregations. It rejects writes, configuration changes, extension loading and access to arbitrary files or URLs. Opening a link or a description never executes SQL. Full-text search requires a separate compatible index.

## Share and download

Readers can download a table as CSV or copy the descriptor URL for an analysis tool or AI agent. The descriptor lists tables in `resources` and columns in `schema.fields`. A client can inspect those definitions without reading the rows. Reading rows requires support for the [release format](/spec/).

Download the selected table’s visible rows, including duplicates, with the release’s column names and order. A CSV download omits the dataset’s version and type information. Keep the release reference for reproducible analysis.

The viewer does not enforce row permissions. Anyone who can fetch a file can read its contents. Exclude private data before distribution and restrict file access at the host. Exports exclude local credentials, query history, working files and installed dependencies.

After building the [Getting Started](/getting-started) sample, try this prompt with an AI agent that can read local files.

> Read `dist/datapackage.json`. List the tables and show the column names and types for `main.sales`. Include column descriptions where available.

## When a read fails

- If the descriptor fails validation or its pinned digest changes, stop opening the release. Never silently switch to a newer release.
- If a table is missing or cannot be read correctly, identify the affected table. Never substitute a scan of every Parquet file.
- If Icebird fails to load, keep the verified catalog available. Report the failure and allow retry.
- Cross-origin data hosts must allow the site to read the referenced files. Check [CORS and HTTP Range](/guides/share) when requests fail or downloads are unexpectedly large.
