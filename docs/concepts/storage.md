---
title: Builds and releases
---

A project is where you edit data and models. A release is a fixed version of the dataset that readers can use independently. Both can use the same storage. What matters is which state the reader opens.

## Build with DuckDB and DuckLake

`fdl build` runs SQL through DuckDB. [DuckLake](https://ducklake.select/docs/stable/specification/introduction) tracks the tables, their schemas and the files that make up each table. Its working catalog lets you update rows and run [dbt models and tests](/guides/dbt) locally without a catalog server.

A snapshot records the state of the database at one point in time. FDL selects one DuckLake snapshot for the release so a table and its totals reflect the same changes.

## Distribute tables with Apache Iceberg

The release starts at `datapackage.json`. It lists the tables and points to a specific Iceberg metadata file for each one. Iceberg tells the reader which Parquet data files to read and which deletions to apply. Readers need no access to the author’s DuckLake catalog.

Compatible, immutable Parquet files can be shared. When a file cannot represent the selected rows and columns correctly, FDL writes the affected data for the release. Keep all referenced files accessible for as long as you retain the release.

## Pin a dataset version

An Iceberg snapshot covers one table. An FDL release fixes the set of tables, descriptions and [profiles](/reference/profiles) that belong together. When you install a release, [datapackage.lock](/spec/lock) records your selection. A new release changes the query result only after you [update the dependency](/guides/dependencies).

See [storage and access](/reference/storage) for remote data and [the dataset release format](/spec/) for the exact descriptor fields.
