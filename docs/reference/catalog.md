---
title: Dataset catalog
---

The catalog is a browser interface to one [dataset release](/spec/). It lets readers explore tables, inspect columns, run SQL and download data. A [registry](/concepts/registries) helps people find releases by name. The catalog can open a release without a registry.

## What the catalog opens

| Entry point | Tables available in SQL | Where the data lives |
| --- | --- | --- |
| `fdl preview` | Last successful build and installed dependencies | Project output and locked references |
| `fdl export --site` | Exported release only | Bundled under `site/dataset/` |
| `fdl export --site --from URL` | Referenced release only | Original host, with the descriptor URL and digest pinned |

The local preview also works with installed dependencies alone. Export writes files locally. To share them, follow the [hosting guide](/guides/site). The exported site works with the preview stopped.

## Browse tables and columns

The first screen shows the dataset name, version and table list. Readers can open the distribution copy of `datapackage.json` from this screen and copy its URL when hosted. Show the description, sources and licenses when supplied, including any terms specific to a table.

Select a table to see its qualified name, description and columns in schema order. Show each column’s name, type and any description or declared constraints. The catalog reads this information from the descriptor without loading a SQL engine or scanning data files.

Show [statistics and sample rows](/reference/profiles) only for the selected release. Label estimates and distinguish missing counts from zero. If a profile is missing, omit the unavailable information. Never start a full scan just to fill a gap. Filtering table names does not search the contents of rows.

## Browse rows without SQL

The catalog includes the FDL.js reader. Open a table, choose columns, filter rows and page through the results. These operations and table CSV downloads work without loading the SQL engine.

Some filters require scanning the entire table even if few rows match. Use the SQL editor to sort the full table or join multiple tables.

## Query the release

Open the SQL editor to load the browser query engine. No separate DuckDB installation, FDL extension or server-side SQL endpoint is required. Run a single read-only query against tables in the catalog. Use `schema.table` for the release and `alias.schema.table` for a dependency in local preview.

```sql
SELECT product, units, revenue
FROM main.sales
ORDER BY revenue DESC
```

Results show column names, types and rows. Distinguish an empty result from an error. Readers can cancel a query, edit the SQL and run it again. If the display limits rows, show that the result is partial. A display limit does not limit network traffic.

The editor accepts queries over the exposed tables, including joins and aggregations. It rejects writes, configuration changes, extension loading and access to arbitrary files or URLs. Opening a link or a description never executes SQL. Full-text search requires a separate compatible index.

## Share and download

Readers can download a table as CSV or copy the descriptor URL for an analysis tool or AI agent. The descriptor lists tables in `resources` and columns in `schema.fields`. A client can inspect those definitions without reading the rows. Reading rows requires support for the [release format](/spec/).

Download the selected table’s visible rows, including duplicates, with the release’s column names and order. A CSV download omits the dataset’s version and type information. Keep the release reference for reproducible analysis.

The viewer does not enforce row permissions. Anyone who can fetch a file can read its contents. Exclude private data before distribution and restrict file access at the host. Exports exclude local credentials, query history, working files and installed dependencies.

## When a read fails

- If the descriptor fails validation or its pinned digest changes, stop opening the release. Never silently switch to a newer release.
- If a table is missing or cannot be read correctly, identify the affected table. Never substitute a scan of every Parquet file.
- If the SQL engine fails to load, keep the verified catalog available. Report the failure and allow retry.
- Cross-origin data hosts must allow the site to read the referenced files. Check [CORS and HTTP Range](/guides/share) when requests fail or downloads are unexpectedly large.
