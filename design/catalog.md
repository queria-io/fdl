# Catalog reads and browser SQL

[日本語](catalog.ja.md) · [Catalog requirements](../docs/reference/catalog.md) · [Release contract](../docs/spec/index.md)

This viewer shows the tables of one dataset. The [registry catalog](federation.md) supports search across datasets.

## Decision

Use the same FDL.js and Icebird stack in `fdl preview` and `fdl export --site`. Icebird is the only catalog SQL engine. Do not bundle, download, offer or fall back to DuckDB-Wasm. DuckDB and DuckLake still handle builds. The [native DuckDB extension](duckdb.md) remains a separate client.

- The UI gets definitions, profiles, rows and SQL results from FDL.js. Start with the descriptor and requested profiles. Load Icebird on first row access, CSV download or SQL execution. Bundle all required JS with the site and require no external CDN.
- In preview verify the [commit](build.md) ID and its unversioned descriptor. For a bundled site validate the tagged release. Scope caches to the commit ID or release digest.
- FDL.js verifies releases, resolves names and restricts file access. Register installed dependencies only in local preview. Keep the same reader usable by independent apps.
- Icebird reads Iceberg and executes SQL through public APIs. Use the same table bindings for browsing and SQL. Never substitute a page-local sort for a global sort.

## Install-time name collisions

The CLI checks the explicit `--as` value or, by default, the verified dataset name against `roots`. If another dependency owns the key, exit nonzero and emit the [install guide diagnostic](../docs/guides/install.md#when-dataset-names-collide) on stderr. Do not rewrite the lock or automatically assign an alias.

Identify the conflicting name and existing source. If the handle cannot be verified, use the locked publisher ID and dataset name. Preserve the requested source, version selector and `--registry` in the retry example, with exactly one `--as`. Suggest a valid unused alias such as `osaka_population`. If none can be suggested, ask for an unused alias.

## Name resolution in FDL.js

On first install, `fdl install example/coffee_shop` resolves the default release and records the verified dataset name `coffee_shop` in `datapackage.lock` under `roots`. An explicit `--as` overrides the name. On a collision with another dependency, leave the lock unchanged and suggest `--as`. Preview can open installed tables from the lock without a local commit.

1. When opening a commit or release, build a binding map from verified `resources[].name` entries. Resolve `main.sales` in the current commit or release and `geo.main.places` as `main.places` in the release locked under `geo`. Reject duplicate, unknown or expired bindings. Never guess an alias or fall back to the latest release.
2. Use SQL tokenization and syntax-aware scope handling to identify relation references in FROM and JOIN clauses before Icebird parses dotted names. Map only registered relations to collision-free internal identifiers. Never use global regex replacement. Preserve column references, aliases, comments, literals, CTEs and subquery scopes. Reject syntax that cannot be resolved safely.
3. For each referenced table, pass verified metadata and a restricted resolver to `icebergDataSource` and await initialization. Supply the resulting sources under their internal identifiers in the `tables` map of `icebergQuery`. For example, map `FROM main.sales AS s` to `FROM fdl_t0 AS s` and leave `s.revenue` unchanged. Report errors using the original names.
4. Report unsupported syntax, functions, delete semantics and types explicitly. Keep verified metadata available after query errors.

## Evidence and limits

A local Chrome 159 test with Icebird 0.10.8 wrote the two sample rows and appended a third. The pinned metadata returned Latte 15 and Espresso 12, a sum of 27 and two self-join matches via separate names. The latest table had three rows. Icebird rejected the dot in `main.sales` but accepted `"main.sales"`. This test did not exercise FDL.js name resolution.

The test JS bundle weighed 172,732 bytes gzipped. A separate DuckDB-Wasm EH measurement totaled about 8.3 MB gzipped before extensions. These are different artifacts. Measure actual site size and latency separately. The current `@queria-io/fdl` uses DuckLake’s `tables.json`. Support for the new release format and name resolution still require implementation.

## Implementation gates

1. Verify commit or release identity and the exact metadata bytes used for scans. Route all reads through a constrained loader. Validate nested manifest, data and delete references against allowed release locations, including redirects. A separate verified fetch followed by an unchecked refetch is insufficient. Never discover a newer snapshot, glob files or ignore deletes.
2. Keep trusted setup separate from reader SQL. Require a parsed single read-only statement and restrict bound functions and relations. Enforce network and filesystem limits outside the SQL text check. A Worker alone is not a sandbox for data access. If the reader cannot enforce these restrictions, leave SQL unavailable. Treat metadata as untrusted text.
3. Cancel by interrupting work or replacing the Worker. Discard stale results on release changes. Scope caches to release digest and authorization context. Record cold asset bytes, startup time, requests, transferred data, memory and cancellation latency separately. Choose limits after measuring representative browsers.

## Acceptance tests to implement

| ID | Input and action | Expected result |
| --- | --- | --- |
| C01 | Block Icebird and open the sample | Four table definitions remain readable even when row access and SQL fail. |
| C02 | Preview, tag the same commit, then export under a subpath and stop preview. Block external CDNs and run the example in both modes. | Same two rows, Latte 15 and Espresso 12. Dependencies appear only in preview. |
| C03 | Compare actual builds with native DuckDB across rename, nulls, duplicates, empty tables, deletes and a join | Identical schemas and row multisets in SQL and table CSV after typed parsing. Unsupported semantics fail explicitly. |
| C04 | Change a pinned descriptor, break a manifest, deny CORS, ignore Range, or serve an old profile | No version drift, fabricated statistics or silent repeated full downloads. Report affected reads. |
| C05 | Try writes, multiple statements, external reads, escaping redirects and SQL in metadata | No mutation, unauthorized request or automatic execution. Inspect the network log. |
| C06 | Cancel a large query, switch releases and retry across Chromium, Firefox and WebKit | Responsive catalog, no stale results, measured resource costs. |
| C07 | Select columns, filter, page and export CSV in both viewers | Match SQL on the pinned release with no missing or repeated rows at page boundaries. |
| C08 | Inspect assets and requests during initial display, browsing and SQL | No Icebird needed initially. Rows and SQL share one Icebird implementation. No DuckDB-Wasm dependency, output or fetch. |
| C09 | Run unquoted `main.sales` and the dependency join guide | Sales sum to 27. The join returns 11 before updating geo alone and 4 and 7 after. Export rejects dependency aliases. |
| C10 | Exercise dotted literals, comments, column aliases, CTEs, unknown tables and unsupported functions | Only relation references change. Invalid bindings fail without engine fallback. |
| C11 | In an empty directory run `fdl install example/coffee_shop`, `fdl preview` and `SELECT * FROM coffee_shop.main.sales` | Return two rows without initialization. Reject a different dataset with the same name. Accept it with `--as cafe` and preserve the original binding. |
| C12 | In an empty directory run `fdl install https://fdl.queria.io/examples/coffee_shop/1.0.0/datapackage.json`, `fdl preview` and `SELECT * FROM coffee_shop.main.sales ORDER BY revenue DESC` | Return Latte then Espresso from version 1.0.0 without contacting a registry. |
| C13 | Install `tokyo/population`, then `osaka/population`. | Exit nonzero. Stderr includes `population`, `tokyo/population` and `fdl install osaka/population --as osaka_population`. Lock bytes remain identical. |
| C14 | Retry with `--as population`, then `--as osaka_population`. | The occupied alias fails as before. The unused alias succeeds. DuckDB and preview resolve `population` to Tokyo and `osaka_population` to Osaka. |

These tests are pending. Verify relative paths, access controls and integrity on actual exported sites.
