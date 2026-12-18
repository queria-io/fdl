---
title: Builds and releases
---

[`fdl build`](/reference/cli#fdl-build) creates and validates tables, then saves a commit. Rebuilding replaces the latest output in `dist/` and preserves saved commits.

[`fdl push`](/guides/share) copies the selected commit to a versioned destination. The [release](/concepts/versioning) becomes available when readers can access that version. Copying files to private storage alone does not publish them.

## Build with DuckDB and DuckLake

`fdl build` runs SQL through DuckDB. [DuckLake](https://ducklake.select/docs/stable/specification/introduction) tracks the tables, their schemas and the files that make up each table. Its working catalog lets you update rows and run [dbt models and tests](/guides/dbt) locally without a catalog server.

FDL stores the working catalog in a local DuckDB file. Only one process can update a catalog at a time. A single dbt process can run multiple models in parallel.

While a build runs, `fdl preview` and `fdl push` default to the last successful build. Wait for the new build to succeed before running `fdl push` to share your changes.

A snapshot records the state of the database at one point in time. FDL selects one DuckLake snapshot for the release so a table and its totals reflect the same changes.

## Distribute tables with Apache Iceberg

The release starts at `datapackage.json`. It lists the tables and points to a specific Iceberg metadata file for each one. Iceberg tells the reader which Parquet data files to read and which deletions to apply. Readers need no access to the author’s DuckLake catalog.

Compatible, immutable Parquet files can be shared. When a file cannot represent the selected rows and columns correctly, FDL writes the affected data for the release. Keep all referenced files accessible for as long as you retain the release.

## Pin a dataset version

An Iceberg snapshot covers one table. An FDL release fixes the set of tables, descriptions and [profiles](/reference/profiles) that belong together. When you install a release, [datapackage.lock](/spec/lock) records your selection. A new release changes the query result only after you [update the dependency](/guides/dependencies).

See [storage and access](/reference/storage) for remote data and [the dataset release format](/spec/) for the exact descriptor fields.
