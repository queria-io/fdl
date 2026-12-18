---
title: FDL Architecture
sidebar:
  label: Architecture
---

FDL lets authors build tables in one environment and readers query them in another. A [release](/concepts/versioning) connects the two through a dataset descriptor and the files it references.

![Authors build tables and distribute a release. Readers run SQL in the browser.](/architecture.svg)

In [Getting Started](/getting-started), the author joins orders and products during the [build](/concepts/storage) to create the sales table. Readers query the published table by its name, `main.sales`.

In the [browser catalog](/reference/catalog), FDL.js binds table names to a release and Icebird reads tables and runs SQL.

## From a name to a table

![Open the descriptor through a registry or URL and follow Iceberg metadata to Parquet.](/lookup.svg)

The [registry](/concepts/registries) resolves a name and version to the descriptor’s location. Readers who know the URL or path can open it directly. Installing the dataset in a project records the selected release in [datapackage.lock](/spec/lock).

## Standards used by FDL

| Standard | Role |
| --- | --- |
| [DCAT 3](https://www.w3.org/TR/vocab-dcat-3/) | A [data catalog](/concepts/catalogs) lists datasets and the location of each release. |
| [Data Package 2.0](https://datapackage.org/standard/data-package/) | The dataset descriptor lists the tables and where to open them. |
| [Apache Iceberg](https://iceberg.apache.org/spec/) | The table format identifies the files and deletions that apply to a particular snapshot. |
| [Apache Parquet](https://parquet.apache.org/docs/overview/) | The data file format groups values by column. |
