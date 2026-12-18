# FDL engineering design

[日本語](README.ja.md)

These notes explain how the Rust implementation will meet the [public specification](../docs/spec/index.md). They live outside the documentation site but are visible in the repository. Keep credentials and private operational details out of them.

## Where to make a change

- Describe observable behavior in the CLI reference or guides. Put requirements that independent readers and writers must agree on in `docs/spec/`.
- In `design/`, link to those rules and record the decision, its rationale, state changes, failure recovery and remaining choices. A design note cannot override a public contract.
- Describe each acceptance case with inputs, operation and expected outcome. Add a link to the executable test when it exists. A passing example or a written case alone does not establish implementation coverage.

Update the affected pages and tests together in the same PR. Keep the English and Japanese notes aligned. Record unresolved choices separately so parallel implementations do not treat them as agreed behavior.

## Design coverage

| Area | Current record | Still open |
| --- | --- | --- |
| Project to release | [Build and validation](build.md) | Staging layout and crash recovery |
| DuckLake and Iceberg | [Storage boundaries](../docs/concepts/storage.md) and [backend acceptance criteria](../CONTRIBUTING.md#dbt-compatibility) | File reuse checks, delete conversion and rewrite cost |
| Distribution | [Publication rules](../docs/spec/index.md#publication-and-reads) | Conditional writes per storage backend, retention and collection of abandoned uploads |
| Dataset catalog | [FDL.js and Icebird](catalog.md) | Name resolution, access controls and exported-site validation |
| Multi-dataset catalogs | [DCAT and registry sync](federation.md) | Source verification and polling policy |
| DuckDB extension | [Attachment and reads](duckdb.md) | Extension API, Rust bindings and distribution |
| Dependencies | [Lockfile](../docs/spec/lock.md) and [registry](../docs/spec/registry.md) | Cache eviction and offline verification |

The existing Python tests and `cases/` fixtures exercise the earlier implementation. Recheck their assumptions before reusing them for the Rust CLI.
