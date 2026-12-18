---
title: Build tables with dbt
---

Use an existing dbt project to build the tables in a dataset. Keep your SQL, macros, sources and tests in dbt. FDL manages the working database and prepares the selected results as Iceberg tables. Only authors running dbt models need a dbt environment.

## Build an existing model

To add FDL to an existing dbt project, run this command in the directory containing `dbt_project.yml`. Skip this step if `datapackage.json` already exists.

```sh
fdl init
```

Activate the project’s Python environment with dbt Core, dbt-duckdb and the project’s dependencies installed. Use a trusted project. FDL runs its macros and hooks.

Suppose `stg_places` produces the town records from [Build a table from CSV](/guides/csv). Save the following model as `models/town_counts.sql`.

```sql
{{ config(materialized='table') }}

select postal_code, count(*) as towns
from {{ ref('stg_places') }}
group by postal_code
```

For a dbt-only project, leave the input `resources` empty. Keep model definitions in dbt. The selected output tables populate the build descriptor. A dbt `ref` does not publish an FDL dependency.

```sh
fdl build --dbt --select +town_counts --table main.town_counts
fdl preview
```

Open the printed URL in your browser and run this query in the SQL editor.

```sql
SELECT towns FROM main.town_counts WHERE postal_code = '0012345'
```

The query returns `2`. Stop the preview with Ctrl+C in your terminal. The leading `+` includes upstream models in the build. Only `main.town_counts` enters the dataset. This example uses the `main` schema and the model name as the relation name. If dbt assigns an alias or custom schema, pass the resulting relation name to `--table`.

`fdl build` executes models with `fdl run`, validates them with `fdl test` and saves the result with `fdl commit`.

When rebuilding part of a dataset, keep unselected tables from the last successful build. On the first build, include all required outputs. Never reuse an older result for a selected model that failed.

## Update and verify

- FDL supplies a local DuckLake target to dbt-duckdb. Keep credentials for external sources in the project environment. dbt-duckdb opens the working catalog directly. FDL starts no catalog server, even temporarily.
- Use dbt’s incremental models and keys to define how to update rows. Selection controls which models run. It does not identify which source records changed. Use `--full-refresh` to rebuild selected incremental models from scratch.
- FDL reads the current run’s manifest and results to resolve names, dependencies and [descriptions](/guides/metadata). It checks actual column types against the output. Views used as release tables are evaluated at build time. Ephemeral models can supply inputs. They have no standalone table to export.
- If a required model or test fails, FDL exits with an error and preserves the previous successful dataset. Correct the input and rerun the build. Verify the results before [sharing the release](/guides/share).

## Where dbt writes

This workflow runs dbt Core with dbt-duckdb against a local DuckLake catalog. FDL saves the selected outputs as Iceberg tables. You can build and test locally without an Iceberg REST endpoint.

[dbt v2 also supports writing directly to Iceberg](https://docs.getdbt.com/docs/build/iceberg/adapters/duckdb-iceberg-support) with DuckDB for `table` and `incremental` models. That workflow uses a configured catalog. A table managed through a REST endpoint can change independently of an FDL release. To reproduce the release, read the metadata pinned in [datapackage.json](/spec/).
