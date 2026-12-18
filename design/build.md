# From a project to a release

[日本語](build.ja.md) · [Design index](README.md)

Scope: [project definition](../docs/reference/project.md), [build command](../docs/reference/cli.md#fdl-build), [release format](../docs/spec/index.md). This describes the target behavior for Rust. The acceptance cases below are pending automation.

This flow applies to dataset projects. Route catalog descriptors to the [catalog build](federation.md) instead.

## Decision and rationale

Declare the CSV or Parquet files that form the dataset in `resources`. Optional `fdl:scripts` in the development `datapackage.json` maps names to shell commands. External tools choose how to produce the files. Ignore any project `version`. A tag supplies the version later.

A commit retains immutable references to tables, descriptions, attachments, profiles and indexes under one ID. Keep history outside `dist/`. Write the latest commit descriptor to `dist/datapackage.json` without `version`. Protect files referenced by retained commits during rebuilds and cleanup.

## Working catalog concurrency

Use a local DuckDB file for the DuckLake catalog. SQLite is not a default dependency. DuckLake handles incremental updates and transactions. FDL converts the completed state to Iceberg and reuses compatible Parquet files to limit rewrites.

- Acquire a per-catalog OS lock for working state updates, script execution, commits and maintenance. Wait for the lock and abort without writing on timeout. Inspect state before resuming writes after abnormal termination.
- Allow one writer process per catalog. Scripts produce files outside the working catalog. They may parallelize their own work. Direct writes outside FDL bypass the lock.
- Reads and transfers resolve their target once at startup and retain its files throughout the operation. They never open the working catalog in another process. Remote pointer updates require separate conditional writes at the destination.

## Build and individual commands

`fdl run NAME` executes exactly one named command from the project root through the platform shell. Reject a missing or unknown name, duplicate JSON keys and empty commands before spawning a process. No implicit pre/post hooks. Scripts run with the user’s privileges. Review scripts before running or building a project. Never evaluate script declarations during catalog builds, clone, install, update, preview, publication or registry sync.

`fdl build` holds one lock for the following steps. Invoke the runner directly without reentering the CLI. On failure preserve the previous commit and `dist/`. External side effects cannot be rolled back.

1. Check declarations and locked dependencies. Reject duplicate table names and empty resource lists. Invoke the same runner as `fdl run build` once if `build` is defined. Stop on launch failure or nonzero exit. Without a script, proceed directly to import.
2. Import only declared files into staging. Reject missing files, schema mismatches and conflicting descriptions. A table with a schema and zero rows is valid. `fdl test` performs the same validation without a commit. Only `fdl run test` invokes a command named `test`.
3. `fdl commit` imports and validates existing outputs without invoking scripts. Reuse staged data and successful checks only when the snapshot, input digests, definitions and locked dependencies still match. For a restore, commit the restored snapshot. Neither `test` nor `commit` can skip mandatory checks.
4. During commit prepare Iceberg files, verify schema and visible rows after deletes, finalize paths and hash each metadata file individually. Validate the complete result including the artifacts below against Data Package 2.0 and FDL commit requirements before issuing the ID.

## Descriptions, profiles and indexes

- `fdl docs init [SCHEMA.TABLE]` generates missing `.fdl.yml` files from column definitions and existing comments. Preserve existing definitions. `fdl docs validate` checks references and description consistency.
- `fdl profile` generates statistics and samples. `fdl index` builds search indexes. Both affect working state only.
- `commit` and `build` include profiles and configured indexes by default. Reuse artifacts with matching data, schema, settings and generation method. Generate missing artifacts. `--no-profile` and `--no-index` exclude the corresponding files and references even if already generated.
- Adding artifacts later requires a new commit. Reuse unchanged data files. Leave prior commits, tags and releases untouched.

## History and distribution

- `fdl status` reports pending changes. `fdl diff [ID]` compares working state with a selected commit, defaulting to the latest. `fdl log` lists history. `fdl restore ID` refuses unsaved changes. Restore data, descriptions and artifacts into working state without overwriting source CSV, SQL, configuration, documentation files or history.
- `fdl preview [--commit ID]` opens the specified commit, defaulting to the latest. `fdl tag VERSION [--commit ID]` names a commit using the same selection rule. Accept identical retries and reject reassignment.
- [Repository and Distribution](storage.md) have separate permissions and references. `fdl push` synchronizes development history. `fdl publish PREFIX [--tag VERSION] [--no-latest]` creates a release from a local tag. [Registry enrollment](federation.md) is separate.
- `fdl export --site [--tag VERSION] [--base-url URL]` copies a validated release into a self-contained site. Like publish, it defaults to the sole tag on the current commit. Reject implicit selection with zero or multiple tags. The separate `--from URL` mode references an existing release without selecting a local tag.

## What crosses the boundary

| Input | Release |
| --- | --- |
| Dataset identity, descriptions, provenance and license scope | Preserve these along with merged table and column descriptions. |
| CSV or Parquet path and read options | Replace with an Iceberg reference, its hash and the verified field definitions. |
| `fdl:scripts` | Exclude all commands and script files from `dist/` and releases. |
| `fdl:dependencies` | Expand only declared aliases to the [locked identities](../docs/spec/lock.md). Never reselect a newer release during build. |

## Acceptance cases

Start failure tests with a known good release. Save its descriptor digest and query results before each test. Check both after a failure, then fix the input and retry.

| Case | Operation | Expected outcome |
| --- | --- | --- |
| B01 | Build the [coffee shop](../docs/getting-started.md) without scripts. | Four CSV files including precomputed `data/sales.csv` yield four tables. Latte revenue is 15. The root file is unchanged. |
| B02 | Build an empty project, then declare a zero-row Parquet file. | The first build fails. The second commits the table with its schema. |
| B03 | Rename the sales resource to `main.orders`. | Reject the duplicate before executing scripts. |
| B04 | Install two dependencies and declare one for distribution. Change its requested version without updating the lock. | Only the declared pin appears on the first build. The mismatch fails the next build. |
| B05 | Exit nonzero after writing one file, then exit zero with a required file missing. | Both builds fail without exposing partial results. |
| B06 | Start maintenance and a second build on a busy catalog. | Both wait and leave no changes on timeout. |
| B07 | Start preview and publish from a uniquely tagged commit during a rebuild that completes mid-read. | Both finish using only the previous output. |
| B08 | Kill a writer and retry. | Inspect state before writing and never expose unverified output. |
| B09 | Review A, build B, then preview A by ID and publish A by tag. | Both use A’s data and descriptions. Missing files fail the operation without falling back to B. |
| B10 | Transfer to private staging. | Public permissions and published references remain unchanged. |
| B11 | Run `build --no-profile --no-index`, generate profiles and configured indexes, then commit. | The first commit omits even existing references. Only the new ID includes the artifacts. |
| B12 | Try publish and site bundling with zero, one and multiple tags. | Only one tag permits implicit selection. Tagging leaves `dist/` unchanged. Only the release descriptor gains `version`. |
| B13 | Commit after input edits and after description-only edits. | Reimport changed files. Revalidate description changes while reusing data. |
| B14 | Restore with and without pending changes. | The first attempt fails without modifications. The second restores working state and preserves sources and commits. |
| B15 | Run `docs init` twice on one table. Add a nonexistent column and run `docs validate`. | Preserve existing descriptions and flag the unknown column. |
| B16 | Use a script that increments a counter. Run `fdl run build` and then `fdl build`. | Two increments and only one commit. Bare `fdl run` and unknown names fail without side effects. |
| B17 | Define `test` and run `fdl test`, `fdl commit` and `fdl run test`. | Only the last command invokes the script. |
| B18 | Inspect the release, install it and preview it. | No scripts in the descriptor or output files. No commands run. |

## Open decisions

How should a process identify an interrupted build on restart? Which staged files can be reused safely? Which checks prove file reuse preserves deletion semantics without scanning an entire dataset? The acceptance criteria above apply regardless of the chosen implementation.
