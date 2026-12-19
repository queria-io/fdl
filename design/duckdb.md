# DuckDB read path

[日本語](duckdb.ja.md) · [Public interface](../docs/integrations/duckdb.md)

## Decision

`fdl duckdb` launches native DuckDB and prepares its session. There is no `fdl sql` command accepting SQL strings. Catalog preview continues to use FDL.js and Icebird.

Read `roots` from `datapackage.lock`, verify pinned references and hashes, and attach each root read-only under its locked name. Never resolve the registry default again or open the working DuckLake catalog. On failure discard the session and identify the failed root and cause.

Store different versions of the same publisher’s dataset as separate releases in `datasets`. Each alias in `roots` points to its own release. In the [version comparison example](../docs/guides/install.md#compare-two-versions-of-a-dataset), adding `population_v2` leaves the reference and hash for `population_v1` intact.

Open the interactive shell by default. Only for `--ui`, call `CALL start_ui()` in the same session after attachment and keep the process alive until interrupted. Do not bundle the UI. If startup fails suggest plain `fdl duckdb`. The standalone FDL extension remains independent of the CLI.

DuckDB owns SQL parsing, planning, execution and result formatting. The compatibility target across engines is the released schema and visible rows, including nulls and duplicate counts. SQL dialects, functions and execution plans can differ. The build backend remains DuckDB with DuckLake.

## Standalone extension attachment lifetime

1. Classify the source as a local release path, HTTPS descriptor or registry reference. Direct sources perform no registry lookup. For names, use the explicit registry origin or queria.io. Do not import CLI settings or the current project lock implicitly. Reject a registry option on a direct source.
2. Resolve a name once using the [registry protocol](../docs/spec/registry.md). Check the returned identity and descriptor digest. Read the release through the shared FDL resolver. Never run build instructions or fall back to a different release. Keep registry credentials separate from storage credentials.
3. Validate the descriptor and construct the alias, schema and table mapping before exposing the catalog. Reject collisions without altering existing attachments. Bind identifiers and locations as data. Never interpolate untrusted names or paths into executable SQL. Register only the selected release’s tables.
4. Resolve each scan against its exact Iceberg metadata and verify its hash before use. Honor field IDs, schema changes and deletes. Fail on a missing pinned object or unsupported semantics. Never scan an entire directory of Parquet files as a substitute. Keep the alias read-only without restricting writes to unrelated DuckDB tables.
5. Keep the selection until detach or disconnect. If a pinned object disappears, fail the read. Release catalog state on detach. No operation here writes a lockfile or changes a release.

## Acceptance cases pending automation

| Case | Operation | Expected result |
| --- | --- | --- |
| D01 | Load the installed extension offline and attach the local coffee shop release without the CLI. | Four tables, Latte revenue 15, no network or listener. |
| D02 | Attach the same release by URL and exact registry name under separate aliases. Join against local data. | Same rows and types. Only the named attachment looks up the registry. |
| D03 | Move the registry default after attachment. | Existing queries retain the old selection. Reattaching without a version picks up the new default. An unavailable exact version fails. |
| D04 | Try conflicting aliases, corrupt metadata and a write to the release. | Reject the offending operation. Preserve prior attachments, local writes and the release. |
| D05 | Compare a release with renamed columns, duplicates and deletes in preview and DuckDB. | Both match the expected visible rows and schema. |
| D06 | Install by URL and run `SELECT * FROM coffee_shop.main.sales` in `fdl duckdb` and `fdl duckdb --ui`. | Same two rows. Shell startup fetches no UI assets. Interrupting UI mode stops its local server. |
| D07 | Install both versions under the guide’s aliases, reopen DuckDB and run `EXCEPT ALL` in both directions. District A changes from 100 to 105. District B stays unchanged. | Both aliases retain their pins. New minus old returns only A with 105. Old minus new returns only A with 100. |

## Open decisions

Select the DuckDB extension API and Rust binding boundary, verify the Iceberg scan integration across supported DuckDB versions and establish a community distribution process before advertising availability.
