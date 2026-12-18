# From a project to a release

[日本語](build.ja.md) · [Design index](README.md)

Scope: [project definition](../docs/reference/project.md), [build command](../docs/reference/cli.md#fdl-build), [release format](../docs/spec/index.md). This describes the target behavior for Rust. The acceptance cases below are pending automation.

## Decision and rationale

Keep one editable `datapackage.json`. Reuse Data Package fields so a CSV description is useful outside FDL. Put SQL recipes under `fdl:build.models`. A path to SQL identifies a query, while the output table exists only after execution. Building a fresh release descriptor from verified results prevents a source path or command from leaking into a reader’s data references.

After verification, assign a commit ID and retain immutable references to tables, descriptions, associated files and the intended version. Replacing `dist/` or cleaning up files must preserve retained commits. Resolve IDs against the same project history. Publication only recalculates destination-specific paths and hashes without rerunning models. The organization controls approval records and publishing permissions.

## Working catalog concurrency

Use a local DuckDB file for the DuckLake catalog. SQLite is not a default dependency. DuckLake handles incremental updates and transactions. FDL converts the completed state to Iceberg and reuses compatible Parquet files to limit rewrites.

- Acquire a per-catalog OS lock for builds, finalization and maintenance, including dbt launched by FDL. Wait for the lock and abort without writing on timeout. Inspect state before resuming writes after abnormal termination.
- Allow one writer process per catalog. Run independent models in parallel within that process and coordinate conflicting writes to the same row. Use separate catalogs for parallel development. Direct writes outside FDL bypass the lock.
- Reads and pushes pin the requested commit or, by default, the last verified output at their start and retain its files throughout the operation. They never open the working catalog in another process. Remote pointer updates require separate conditional writes at the destination.

## Build sequence

1. Read the root definition and lock. Reject duplicate JSON keys before converting objects into maps. Allow an empty input list in a working draft, including dbt-only projects. The release must have at least one output. A table with no rows is still an output.
2. Resolve inputs, model names and explicit dependency pins. Reject name collisions and conflicting descriptions. A successful Data Package schema check alone cannot detect duplicate resource names or invalid SQL results.
3. Run the selected work in DuckLake. Check actual output columns and required dbt tests. Select one completed snapshot for all exported tables. Keep readers on the last successful build throughout this step.
4. Prepare the Iceberg files. Finalize locations for the target before hashing the metadata bytes. Verify that the selected schema, visible rows and applicable deletes survive conversion. A metadata digest covers only that file.
5. Validate the generated descriptor against Data Package 2.0 and the FDL release rules. Replace local output only after all tables pass. Remote publication is a separate operation that writes the descriptor last.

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
| B02 | Build an empty project, then select a dbt output with zero rows. | The first build fails. The second publishes a local table with its schema and zero rows. |
| B03 | Rename the sales model to `main.orders`. | Reject the duplicate before replacing any output. |
| B04 | Install two dependencies and declare one for distribution. Change its requested version without updating the lock. | Only the declared pin appears on the first build. The mismatch fails the next build. |
| B05 | Fail a required dbt test after one model completes. | No partial set of tables becomes visible. A successful retry includes each row once per source occurrence. |
| B06 | Start maintenance and a second build on a busy catalog. | Both wait and leave no changes on timeout. |
| B07 | Start preview and push during a rebuild that completes mid-read. | Both finish using only the previous output. |
| B08 | Kill a writer and retry. | Inspect state before writing and never expose unverified output. |
| B09 | Review A, build B with the same intended version, then preview and push by A’s ID. | Both use A’s data and descriptions. Missing files fail the operation without falling back to B. |
| B10 | Transfer to private staging. | Public permissions and published references remain unchanged. |

## Open decisions

How should a process identify an interrupted build on restart? Which staged files can be reused safely? Which checks prove file reuse preserves deletion semantics without scanning an entire dataset? The acceptance criteria above apply regardless of the chosen implementation.
