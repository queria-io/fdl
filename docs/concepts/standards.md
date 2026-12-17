---
title: FDL Architecture
sidebar:
  label: Architecture
---

FDL lets authors build tables in one environment and readers query them in another. A [release](/concepts/versioning) connects the two through a dataset descriptor and the files it references.

![Authors build tables and distribute a release. Readers run SQL locally.](/architecture.svg)

In [Getting Started](/getting-started), the author joins orders and products to build the sales table, `main.sales`. Readers query the published table by name without connecting to the author’s DuckLake catalog.

In the [browser catalog](/reference/catalog), FDL.js binds table names to a release and Icebird reads tables and runs SQL. The DuckDB reader in the diagram is a separate way to [open that release in native DuckDB](/integrations/duckdb).

## From a name to a table

![Open the descriptor through a registry or URL and follow Iceberg metadata to Parquet.](/lookup.svg)

The [registry](/concepts/registries) resolves a name and version to the descriptor’s location. Readers who know the URL or path can open it directly. Installing the dataset in a project records the selected release in [datapackage.lock](/spec/lock).

## Standards and formats

Three standards connect the release descriptor to the values in the table.

| Standard | Role |
| --- | --- |
| [Frictionless Data Package 2.0](https://datapackage.org/standard/data-package/) | The dataset descriptor lists the tables and where to open them. |
| [Apache Iceberg](https://iceberg.apache.org/spec/) | The table format identifies the files and deletions that apply to a particular snapshot. |
| [Apache Parquet](https://parquet.apache.org/docs/overview/) | The data file format groups values by column. |

## Data Package and datapackage.json

Data Package defines how to share data along with its description. FDL stores the descriptor in `datapackage.json`. Two specifications within the standard describe the sales table and its columns.

- [Data Resource](https://datapackage.org/standard/data-resource/) describes one entry in `resources`. In the release descriptor, find the entry named `main.sales` and follow its `path` to the Iceberg metadata for that table.
- [Table Schema](https://datapackage.org/standard/table-schema/) describes columns and constraints. The `schema.fields` array lists the names and types of `product`, `units`, and `revenue`.

The [project descriptor](/reference/project) uses the same standard. For CSV input, [Table Dialect](https://datapackage.org/standard/table-dialect/) describes settings such as the delimiter. Readers of the built table need no CSV settings.

## Where DuckLake fits

During a [build](/concepts/storage), DuckDB runs SQL and [DuckLake](https://ducklake.select/docs/stable/specification/introduction) tracks the working tables and their changes. FDL takes the tables from a single point in time and points the release descriptor at each table’s Iceberg metadata. Readers can open the release without the author’s DuckLake catalog.

## What FDL adds

An Iceberg snapshot belongs to one table. An FDL release identifies which snapshots of the sales table and its source orders belong together.

- The [dataset format](/spec/) defines the `schema.table` naming convention and how to record the table references together.
- The project’s `fdl:build` field describes how to build tables from inputs. FDL omits it from the release descriptor.
- [datapackage.lock](/spec/lock) records which releases a project uses for its dependencies.
- The [registry protocol](/spec/registry) defines how to find a descriptor by name and version. Readers with the descriptor URL can open it directly.
