---
title: Builds and releases
---

[`fdl build`](/reference/cli#fdl-build) creates, validates and saves a dataset as a commit. [`fdl push`](/guides/share) transfers a saved commit to a destination.

```sh
fdl build
fdl preview
```

Stop the preview with Ctrl+C, name the current commit and share it.

```sh
fdl tag 1.0.0
fdl push ../releases/coffee_shop
```

`fdl tag` only names a commit. The [release](/concepts/versioning) written by `push` under `../releases/coffee_shop/1.0.0/` carries the tag name as `version`. Destination permissions determine who can read it.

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

If a build writes data remotely, `push` reuses matching destination files. When all data is present, only metadata needs transfer. No query or profile runs again.

Compatible, immutable Parquet files can be shared. When a file cannot represent the selected rows and columns correctly, FDL writes the affected data for the release. Keep all referenced files accessible for as long as you retain the release.

## Pin a dataset version

An Iceberg snapshot covers one table. An FDL release fixes the set of tables, descriptions and [profiles](/reference/profiles) that belong together. When you install a release, [datapackage.lock](/spec/lock) records your selection. A new release changes the query result only after you [update the dependency](/guides/dependencies).

See [storage and access](/reference/storage) for remote data and [the dataset release format](/spec/) for the exact descriptor fields.
