# DuckDB read path

[日本語](duckdb.ja.md) · [Public interface](../docs/integrations/duckdb.md)

## Decision

The CLI builds, distributes and installs datasets. It does not expose a SQL execution command. Preview serves a local read-only viewer. The DuckDB extension implements read-only dataset attachment inside DuckDB, without spawning the CLI or a catalog service. Neither viewer nor extension is a dependency of the other.

DuckDB owns SQL parsing, planning, execution and result formatting. The compatibility target across engines is the released schema and visible rows, including nulls and duplicate counts. SQL dialects, functions and execution plans can differ. The build backend remains DuckDB with DuckLake.

## Attachment lifetime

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

## Open decisions

Select the DuckDB extension API and Rust binding boundary, verify the Iceberg scan integration across supported DuckDB versions and establish a community distribution process before advertising availability.
