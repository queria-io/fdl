---
title: FDL Architecture
sidebar:
  label: Architecture
---

FDL groups related tables into a [dataset](/concepts/datasets) that you can share as a read-only database. Readers choose a version for each project and run SQL locally with the original table names and column types.

## Publishing and updating a dataset

Suppose a city publishes version `1.1.0` of its population data and changes the [registry](/concepts/registries) default from `1.0.0` to `1.1.0`.

![After the city publishes the data, the map app updates to 1.1.0 with fdl update. The research report stays pinned to 1.0.0.](/architecture.svg)

The city saves a local commit with [`fdl build`](/concepts/storage) and labels it with [`fdl tag`](/concepts/versioning). The city distributes only the tagged release with `fdl publish`. Development history stays in the city’s repository.

Publishing a new version leaves existing installations unchanged. The map app omitted the version at install time, so [`fdl update`](/guides/dependencies) selects the new default. The report specified `@1.0.0`, so the same command skips it.

## From SQL to a table

`fdl install` checks the registry’s version list for `city/population`. It records the selected version, the location of the release’s `datapackage.json` and its hash in [datapackage.lock](/spec/lock). Installing from a [descriptor URL or path](/guides/install) skips the registry.

When the report author starts [`fdl duckdb`](/integrations/duckdb), FDL reads the lockfile and attaches version `1.0.0` as `population`.

![The report resolves population to version 1.0.0. Its datapackage.json points to Iceberg metadata for main.population, which identifies the Parquet files to read.](/lookup.svg)

In `population.main.population`, the first `population` is the project’s local name for the dataset. The rest, `main.population`, identifies the table in the release. The report reads the distributed files without connecting to the city’s development database.

## What each release file contains

| File | Contents | Standard |
| --- | --- | --- |
| `datapackage.json` | Table names and the location of each table’s Iceberg metadata. | [Data Package 2.0](https://datapackage.org/standard/data-package/) |
| Iceberg metadata | References to the data files and deletion information for this version. | [Apache Iceberg](https://iceberg.apache.org/spec/) |
| Parquet files | Values such as district names and population counts, stored by column. | [Apache Parquet](https://parquet.apache.org/docs/overview/) |

## Static databases

The city serves files. Readers run SQL on their own devices to group the same population figures by district or age. The city has no query server to maintain.

This pattern of serving files and running queries on the reader’s device is called a static database. See [staticdatabase.org](https://staticdatabase.org/) for details and examples beyond FDL.
