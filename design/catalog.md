# Catalog reads and browser SQL

[日本語](catalog.ja.md) · [Catalog requirements](../docs/reference/catalog.md) · [Release contract](../docs/spec/index.md)

## Decision · use FDL.js for catalog reads

Bundle the FDL.js reader in both preview and static sites. The UI gets table definitions, profiles and rows through the same reader available to independent web apps. Keep UI state and the SQL editor outside the library.

1. On first load, FDL.js validates `datapackage.json` and pins the release. Fetch profiles and samples only for requested tables.
2. Load the Iceberg and Parquet reader when actual rows are requested. Use it for column selection, filters, paging and table CSV downloads. Use SQL for global ordering and aggregation. Never present sorting a single page as a global sort.
3. Give the SQL editor verified table names and Iceberg metadata references from that same release. The engine scans the tables directly. Do not materialize all rows in FDL.js or require an Icebird bridge for SQL.

The current `@queria-io/fdl` reader uses DuckLake's `tables.json` and Parquet. Reading the new release format requires Data Package and Iceberg support. Evaluate Icebird's public API and the existing hyparquet reader against deletes and schema evolution before choosing how to combine them.

## Recommendation pending validation

Use DuckDB-Wasm in a dedicated Web Worker, reading the pinned metadata file for each table through the DuckDB Iceberg extension. Keep one viewer for preview and export. The native [FDL extension](duckdb.md) is independent. Engine choice is an implementation detail. This proposal does not add a CLI SQL command or promise every DuckDB feature.

Render the catalog from the descriptor and matching optional profiles. Ship version-matched JS, worker, Wasm and required extensions with the site, resolve URLs relative to its base and load SQL assets only on demand. Follow the [DuckDB-Wasm deployment guide](https://duckdb.org/docs/stable/clients/wasm/deploying_duckdb_wasm). Select a supported exception-handling bundle. Test with public CDNs blocked. Keep spatial support optional.

## Evidence and limits

Local Chromium experiments on 2026-12-17 used test tables, not an exported FDL site. They are evidence for a candidate, not release tests or comparative speed measurements.

- DuckDB-Wasm 1.33.1-dev57.0 (DuckDB 1.5.4) read Iceberg directly. Three fixtures (v2 and v3 at 1,067 rows, v3 at 120,000 rows including synthetic data), three states and two working configurations yielded 18 matching checks covering column rename/addition, position deletes, QUALIFY and ST_Point. Six cross-version anti-joins matched. The browser used no Icebird.
- The tested EH bundle worked unchanged. In the legacy MVP bundle, common-subplan detection encountered unsupported Iceberg scan serialization and exception handling failed. Disabling only `common_subplan` on that connection worked. Recheck the chosen build before considering a workaround. Never disable this globally.
- Icebird 0.10.8 could query a single table and self-join, but unquoted three-part names failed. The Icebird-to-DuckDB bridge passed its fixtures using private delete handling and custom column mapping. A v3 full read transferred 22,396 body bytes in both paths, with eight extra HEADs on the bridge. This excludes engine assets and says nothing about cold start. Avoid two implementations of table semantics.
- A custom DataFusion 50.3.0 Wasm build read Parquet ranges in Chromium and local workerd. Its Iceberg resolver covered append-only v2 and the module alone was 11,688,515 bytes gzipped. Revisit if sharing a runtime across Workers and browsers becomes a requirement.

## Implementation gates

1. Verify release identity and the exact metadata bytes used for scans. Route all reads through a constrained loader. Validate nested manifest, data and delete references against allowed release locations, including redirects. A separate verified fetch followed by an unchecked refetch is insufficient. Use trusted, quoted view bindings in an ephemeral database. Never discover a newer snapshot, glob files or ignore deletes.
2. Keep trusted setup separate from reader SQL. Require a parsed single read-only statement and restrict bound functions and relations. Enforce network and filesystem limits outside the SQL text check. A Worker alone is not a sandbox for data access. If the reader cannot enforce these restrictions, leave SQL unavailable. Treat metadata as untrusted text.
3. Cancel by interrupting work or replacing the Worker. Discard stale results on release changes. Scope caches to release digest and authorization context. Record cold asset bytes, startup time, requests, transferred data, memory and cancellation latency separately. Choose limits after measuring representative browsers.

## Acceptance tests to implement

| ID | Input and action | Expected result |
| --- | --- | --- |
| C01 | Open the sample with SQL assets blocked | Four tables and column metadata, no engine request before opening the editor. SQL failure preserves browsing. |
| C02 | Preview, then export under a subpath and stop preview. Block external CDNs and run the example in both modes. | Same two rows, Latte 15 and Espresso 12. Dependencies appear only in preview. |
| C03 | Compare actual builds with native DuckDB across rename, nulls, duplicates, empty tables, deletes and a join | Identical schemas and row multisets in SQL and table CSV after typed parsing. Unsupported semantics fail explicitly. |
| C04 | Change a pinned descriptor, break a manifest, deny CORS, ignore Range, or serve an old profile | No version drift, fabricated statistics or silent repeated full downloads. Report affected reads. |
| C05 | Try writes, multiple statements, external reads, escaping redirects and SQL in metadata | No mutation, unauthorized request or automatic execution. Inspect the network log. |
| C06 | Cancel a large query, switch releases and retry across Chromium, Firefox and WebKit | Responsive catalog, no stale results, measured resource costs. |
| C07 | Block SQL assets and select columns, filter, page and export CSV in both viewers | No SQL fetch. Results match the pinned release. Check page boundaries for omissions and duplicates using a stable test order. |
| C08 | Measure initial load, row browsing and first SQL use separately | No row reader or SQL code fetched on first load. Record total exported bytes separately from bytes transferred at each step. |

These tests are pending. Recheck relative paths, extension distribution and integrity enforcement on the selected build before shipping.
