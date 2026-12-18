---
title: FDL Architecture
sidebar:
  label: Architecture
---

FDL uses DuckLake to manage tables during development and Apache Iceberg to distribute them.

DuckLake tracks inserts and corrections in transactions. [At commit time](/concepts/storage), FDL generates Iceberg metadata for all tables from the same snapshot. Readers can query the files in a [release](/concepts/versioning) without connecting to the author’s DuckLake catalog.

![FDL manages changes in DuckLake and creates Iceberg metadata at commit time. Readers query the released files in a browser.](/architecture.svg)

Parquet files hold the data. When the [reuse conditions](/concepts/storage) are met, the working tables and the release can share those files. If a file still contains private rows, FDL writes a separate file with only the rows readers may access.

In the [browser catalog](/reference/catalog), FDL.js binds table names to a release and Icebird reads tables and runs SQL.

## From a name to a table

![Open the descriptor through a registry or URL and follow Iceberg metadata to Parquet.](/lookup.svg)

The [registry](/concepts/registries) keeps a version list for each dataset. FDL looks up the version there to locate the release’s `datapackage.json`. Readers who know the URL or path can open it directly. Installing the dataset in a project records the selected release in [datapackage.lock](/spec/lock).

## What each release file contains

| File | Contents | Standard |
| --- | --- | --- |
| `datapackage.json` | Table names and the location of each table’s Iceberg metadata. | [Data Package 2.0](https://datapackage.org/standard/data-package/) |
| Iceberg metadata | References to the data files and deletion information for this version. | [Apache Iceberg](https://iceberg.apache.org/spec/) |
| Parquet files | Values such as product names and sales amounts, stored by column. | [Apache Parquet](https://parquet.apache.org/docs/overview/) |
