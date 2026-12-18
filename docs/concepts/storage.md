---
title: Builds and releases
---

[`fdl build`](/reference/cli#fdl-build) creates and validates a dataset, then saves a local commit. Choose what to share and with whom.

| Destination | Command | Contents |
| --- | --- | --- |
| Repository | `fdl push` | The current commit and its reachable history for collaborators |
| Distribution | [`fdl publish`](/guides/share) | The tagged release and the files readers need |

## Publish directly from a local project

You can distribute a local build without a remote repository.

```sh
fdl build
fdl preview
```

Stop the preview with Ctrl+C, name the current commit and share it.

```sh
fdl tag 1.0.0
fdl publish ../releases/coffee_shop --tag 1.0.0
```

`fdl tag` names the commit. `fdl publish` writes the [release](/concepts/versioning) to `../releases/coffee_shop/versions/1.0.0/` with the tag as `version` in `datapackage.json`. Destination permissions determine who can read it.

The last step updates `latest` to point to `versions/1.0.0/datapackage.json`. Use `--no-latest` when adding older releases to keep the current selection. [Registering the release by name](/guides/registry) is a separate step.

## Build steps

1. [`fdl run`](/reference/cli#fdl-run) imports inputs and runs SQL or dbt models.
2. [`fdl test`](/reference/cli#fdl-test) validates schemas and data.
3. [`fdl commit`](/reference/cli#fdl-commit) combines descriptions with Iceberg metadata, profiles and configured indexes and saves the result.

You can run each step separately. Local builds expose the last successful commit in `dist/`. Failed steps leave saved commits intact.

## Build with DuckDB and DuckLake

`fdl build` runs SQL through DuckDB. [DuckLake](https://ducklake.select/docs/stable/specification/introduction) tracks the tables, their schemas and the files that make up each table. Its working catalog lets you update rows and run [dbt models and tests](/guides/dbt) locally without a catalog server.

FDL stores the working catalog in a local DuckDB file. Only one process can update a catalog at a time. A single dbt process can run multiple models in parallel.

During a build, `fdl preview` opens a saved commit. New commits cannot change the selection of an ongoing push.

A snapshot records the state of the database at one point in time. FDL selects one DuckLake snapshot for the release so a table and its totals reflect the same changes.

## Distribute tables with Apache Iceberg

The release starts at `datapackage.json`. It lists the tables and points to a specific Iceberg metadata file for each one. Iceberg tells the reader which Parquet data files to read and which deletions to apply. Readers need no access to the author’s DuckLake catalog.

## When can files be reused?

The repository and distribution can share storage. Keep development history private and grant readers access only to the files intended for distribution.

`fdl publish` can reuse compatible, immutable Parquet files if readers may access every row and column in them. If a file still contains deleted rows that must stay private, FDL writes a new file with only the permitted data.

Keep [shared files](/spec/storage) as long as any retained commit or release references them. Use a separate distribution copy if storage cannot guarantee retention or access controls.

## Pin a dataset version

An Iceberg snapshot covers one table. An FDL release fixes the set of tables, descriptions and [profiles](/reference/profiles) that belong together. When you install a release, [datapackage.lock](/spec/lock) records your selection. A new release changes the query result only after you [update the dependency](/guides/dependencies).

See [storage and access](/reference/storage) for remote data and [the dataset release format](/spec/) for the exact descriptor fields.
