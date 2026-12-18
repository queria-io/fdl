# From a project to a release

[日本語](build.ja.md) · [Design index](README.md)

Scope: [project definition](../docs/reference/project.md), [build command](../docs/reference/cli.md#fdl-build), [release format](../docs/spec/index.md). This describes the target behavior for Rust. The acceptance cases below are pending automation.

This flow applies to dataset projects. Route catalog descriptors to the [catalog build](federation.md) instead.

## Decision and rationale

The project `datapackage.json` describes inputs with Data Package fields and SQL recipes under `fdl:build.models`. Ignore any project `version`. A tag supplies the version later.

A commit retains immutable references to tables, descriptions, attachments, profiles and indexes under one ID. Keep history outside `dist/`. Write the latest commit descriptor to `dist/datapackage.json` without `version`. Protect files referenced by retained commits during rebuilds and cleanup.

## Working catalog concurrency

Use a local DuckDB file for the DuckLake catalog. SQLite is not a default dependency. DuckLake handles incremental updates and transactions. FDL converts the completed state to Iceberg and reuses compatible Parquet files to limit rewrites.

- Acquire a per-catalog OS lock for working state updates, commits and maintenance, including dbt launched by FDL. Wait for the lock and abort without writing on timeout. Inspect state before resuming writes after abnormal termination.
- Allow one writer process per catalog. Run independent models in parallel within that process and coordinate conflicting writes to the same row. Use separate catalogs for parallel development. Direct writes outside FDL bypass the lock.
- Reads and transfers resolve their target once at startup and retain its files throughout the operation. They never open the working catalog in another process. Remote pointer updates require separate conditional writes at the destination.

## Build and individual commands

`fdl build` runs the shared Rust operations for `run`, `test` and `commit` in sequence under one lock. Each operation can run independently. On failure stop the sequence and preserve the latest commit and `dist/`.

1. `fdl run` checks inputs, model names and locked dependencies before updating DuckLake. Reject duplicate JSON keys before map conversion. Reject name collisions. Allow an empty input list for dbt-only projects.
2. `fdl test` checks actual output columns and required dbt tests. Bind passing results to the snapshot, inputs, models, dependency pins and test definitions.
3. `fdl commit` selects one completed snapshot. Changed inputs or models require another `run`. Changes to descriptions or statistics alone do not. Reuse only matching successful test results and run outstanding required checks. Reject conflicting descriptions or a missing output set. An empty table counts as an output.
4. During commit prepare Iceberg files, verify schema and visible rows after deletes, finalize paths and hash each metadata file individually. Validate the complete result including the artifacts below against Data Package 2.0 and FDL commit requirements before issuing the ID.

## Descriptions, profiles and indexes

- `fdl docs init [SCHEMA.TABLE]` generates missing `.fdl.yml` files using column definitions, comments and dbt descriptions from the latest run or commit. Preserve existing definitions. `fdl docs validate` checks references and description consistency.
- `fdl profile` generates statistics and samples. `fdl index` builds search indexes. Both affect working state only.
- `commit` and `build` include profiles and configured indexes by default. Reuse artifacts with matching data, schema, settings and generation method. Generate missing artifacts. `--no-profile` and `--no-index` exclude the corresponding files and references even if already generated.
- Adding artifacts later requires a new commit. Reuse unchanged data files. Leave prior commits, tags and releases untouched.

## History and distribution

- `fdl status` reports pending changes. `fdl diff [ID]` compares working state with a selected commit, defaulting to the latest. `fdl log` lists history. `fdl restore ID` refuses unsaved changes. Restore data, descriptions and artifacts into working state without overwriting source CSV, SQL, configuration, documentation files or history.
- `fdl preview [--commit ID]` opens the specified commit, defaulting to the latest. `fdl tag VERSION [--commit ID]` names a commit using the same selection rule. Accept identical retries and reject reassignment.
- `fdl push PREFIX [--tag VERSION]` transfers to `PREFIX/VERSION/`. `fdl export --site [--tag VERSION] [--base-url URL]` bundles that release. Both default to the only tag on the latest commit. Fail on zero or multiple tags unless a tag is specified. The separate `--from URL` mode references an existing release without selecting a local tag.
- Write the tag as `version` in the release descriptor. Adjust destination-specific paths and hashes without rerunning models or regenerating profiles or indexes. Validate against the release contract. Transfer only required files, reuse identical content and reject conflicting writes to the same version. Write `datapackage.json` last.
- `fdl push PREFIX --commit ID` transfers only the selected commit to `PREFIX/commits/ID/` for review. Omit the version, ancestors and working files. Never fall back to another commit when a requested ID or file is missing. Destination permissions determine access. Choose private storage for review. The organization manages approvals. [Registry registration](federation.md) is separate.

## What crosses the boundary

| Input | Release |
| --- | --- |
| Dataset identity, descriptions, provenance and license scope | Preserve these along with merged table and column descriptions. |
| CSV path and dialect | Replace with an Iceberg reference, its hash and the verified field definitions. |
| `fdl:build.models` | Include the resulting tables. Omit the instructions and SQL files. |
| `fdl:dependencies` | Expand only declared aliases to the [locked identities](../docs/spec/lock.md). Never reselect a newer release during build. |

## Acceptance cases

Start failure tests with a known good release. Save its descriptor digest and query results before each test. Check both after a failure, then fix the input and retry.

| Case | Operation | Expected outcome |
| --- | --- | --- |
| B01 | Build the [coffee shop](../docs/getting-started.md). | Three CSV inputs and one model become four tables. Latte revenue is 15. The root file is unchanged. |
| B02 | Build an empty project, then select a dbt output with zero rows. | The first build fails. The second commits a local table with its schema and zero rows. |
| B03 | Rename the sales model to `main.orders`. | Reject the duplicate before replacing any output. |
| B04 | Install two dependencies and declare one for distribution. Change its requested version without updating the lock. | Only the declared pin appears on the first build. The mismatch fails the next build. |
| B05 | Fail a required dbt test after one model completes. | No partial set of tables becomes visible. A successful retry includes each row once per source occurrence. |
| B06 | Start maintenance and a second build on a busy catalog. | Both wait and leave no changes on timeout. |
| B07 | Start preview and push from a uniquely tagged commit during a rebuild that completes mid-read. | Both finish using only the previous output. |
| B08 | Kill a writer and retry. | Inspect state before writing and never expose unverified output. |
| B09 | Review A, build B, then preview and push by A’s ID. | Both use A’s data and descriptions. Missing files fail the operation without falling back to B. |
| B10 | Transfer to private staging. | Public permissions and published references remain unchanged. |
| B11 | Run `build --no-profile --no-index`, generate profiles and configured indexes, then commit. | The first commit omits even existing references. Only the new ID includes the artifacts. |
| B12 | Try push and site bundling with zero, one and multiple tags. | Only one tag permits implicit selection. Tagging leaves `dist/` unchanged. Only the release descriptor gains `version`. |
| B13 | Try `commit` after input edits and after description-only edits. | Input changes require another run. Description edits get validated while data is reused. |
| B14 | Restore with and without pending changes. | The first attempt fails without modifications. The second restores working state and preserves sources and commits. |
| B15 | Run `docs init` twice on one table. Add a nonexistent column and run `docs validate`. | Preserve existing descriptions and flag the unknown column. |

## Open decisions

How should a process identify an interrupted build on restart? Which staged files can be reused safely? Which checks prove file reuse preserves deletion semantics without scanning an entire dataset? The acceptance criteria above apply regardless of the chosen implementation.
