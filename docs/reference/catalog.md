---
title: Dataset catalog
---

Browse tables and column descriptions, run SQL and download tables as CSV in your browser. To find published datasets, browse the [registry catalog](/concepts/catalogs).

## Open a local preview

Run `fdl preview` in the directory where you [installed a dataset](/guides/install). To try it with the coffee shop sample, run both commands below.

```sh
fdl install example/coffee_shop
fdl preview
```

Open the printed URL in a browser on the same device. The preview shows the dependencies recorded in [datapackage.lock](/spec/lock). You can explore installed data without `fdl init` or `fdl build`. Press Ctrl+C in the terminal to stop the preview.

In a project you have built, the preview also opens the current commit. To inspect an earlier commit, find its ID with `fdl log` and run `fdl preview --commit ID`.

## Share a static site

A [static site export](/guides/site) opens one release. It excludes other datasets installed locally.

| Command | Data source |
| --- | --- |
| `fdl export --site --tag 1.0.0` | Release bundled under `site/dataset/` |
| `fdl export --site --from URL` | Existing release on its original host. The site pins the descriptor’s HTTPS URL and digest. |

Both commands write to `site/` locally. Serve its contents so readers can open the catalog without installing FDL.

## Browse tables and columns

The first screen shows the dataset name, commit ID (version for a release) and table list. Readers can open the distribution copy of `datapackage.json` from this screen and copy its URL when hosted. Show the description, sources and licenses when supplied, including any terms specific to a table.

Select a table to see its qualified name, description and columns in schema order. Show each column’s name, type and any description or declared constraints. The catalog reads this information from the descriptor without loading a SQL engine or scanning data files.

Show [statistics and sample rows](/reference/profiles) only for the selected commit or release. Label estimates and distinguish missing counts from zero. If a profile is missing, omit the unavailable information. Never start a full scan just to fill a gap. Filtering table names does not search the contents of rows.

## Browse rows without SQL

Select columns, filter rows and page through the results. The catalog uses the same bundled FDL.js and Icebird libraries for browsing rows, downloading CSV files and running SQL.

Some filters require scanning the entire table even if few rows match. Use the SQL editor to sort the full table or join multiple tables.

## Run SQL

In both local preview and the exported site, FDL.js resolves table names and Icebird runs the query in the browser. No SQL server or separate installation is required.

For the installed sample above, include the dataset name in the SQL editor.

```sql
SELECT product, units, revenue
FROM coffee_shop.main.sales
ORDER BY revenue DESC;
```

| Data source | SQL table name |
| --- | --- |
| Installed with `fdl install example/coffee_shop` | `coffee_shop.main.sales` |
| Installed with `--as cafe` | `cafe.main.sales` |
| Locally built commit or release on a static site | `main.sales` |

Local preview lets you [join installed datasets](/guides/join). You don’t need to quote the entire name. Unregistered names return an error.

The editor supports Icebird’s SQL syntax and functions. Unsupported queries return an error. The catalog has no DuckDB-Wasm option. For DuckDB-specific features, [open the same release in native DuckDB](/integrations/duckdb).

Results show column names, types and rows. Distinguish an empty result from an error. Readers can cancel a query, edit the SQL and run it again. If the display limits rows, show that the result is partial. A display limit does not limit network traffic.

The editor accepts one read-only SQL statement at a time over the exposed tables, including joins and aggregations. It rejects writes, configuration changes, extension loading and access to arbitrary files or URLs. Opening a link or a description never executes SQL. Full-text search requires a separate compatible index.

## Share and download

Readers can download a table as CSV or copy the descriptor URL for an analysis tool or AI agent. The descriptor lists tables in `resources` and columns in `schema.fields`. A client can inspect those definitions without reading the rows. Reading rows requires support for the [release format](/spec/).

CSV downloads include all non-deleted rows of the selected table, including duplicates, with the release’s column names and order. A CSV download omits the dataset’s version and type information. Keep the release reference for reproducible analysis.

The viewer does not enforce row permissions. Anyone who can fetch a file can read its contents. Exclude private data before distribution and restrict file access at the host. Exports exclude local credentials, query history, working files and installed dependencies.

After building the [Create a dataset](/guides/create) sample, try this prompt with an AI agent that can read local files.

> Read `dist/datapackage.json`. List the tables and show the column names and types for `main.sales`. Include column descriptions where available.

## When a read fails

- If the descriptor fails validation or its pinned digest changes, stop opening the release. Never silently switch to a newer release.
- If a table is missing or cannot be read correctly, identify the affected table. Never substitute a scan of every Parquet file.
- If Icebird fails to load, keep the verified catalog available. Report the failure and allow retry.
- Cross-origin data hosts must allow the site to read the referenced files. Check [CORS and HTTP Range](/guides/share) when requests fail or downloads are unexpectedly large.
