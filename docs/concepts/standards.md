---
title: FDL Architecture
sidebar:
  label: Architecture
---

Publishers group related tables into a [dataset](/concepts/datasets) and publish a version. Each project adds the version it needs as a dependency.

![A city publishes population data to a registry. A map app uses version 1.1.0 while a research report keeps 1.0.0.](/architecture.svg)

The city [builds the dataset](/concepts/storage) and [tags the commit](/concepts/versioning) as `1.1.0`. Once the city publishes it to a [registry](/concepts/registries), readers can request `@city/population@1.1.0`.

[Updating the dependency](/guides/dependencies) in the map app leaves the report’s `datapackage.lock` pinned to `1.0.0`. Both projects can query the data without connecting to the city’s development database.

## From a name to a table

![Open the descriptor through a registry or URL and follow Iceberg metadata to Parquet.](/lookup.svg)

The [registry](/concepts/registries) keeps a version list for each dataset. FDL looks up the version there to locate the release’s `datapackage.json`. Readers who know the URL or path can open it directly. Installing the dataset in a project records the selected release in [datapackage.lock](/spec/lock).

## What each release file contains

| File | Contents | Standard |
| --- | --- | --- |
| `datapackage.json` | Table names and the location of each table’s Iceberg metadata. | [Data Package 2.0](https://datapackage.org/standard/data-package/) |
| Iceberg metadata | References to the data files and deletion information for this version. | [Apache Iceberg](https://iceberg.apache.org/spec/) |
| Parquet files | Values such as district names and population counts, stored by column. | [Apache Parquet](https://parquet.apache.org/docs/overview/) |
