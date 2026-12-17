---
title: Datasets
---

A dataset groups related tables and their descriptions under one name. For example, `coffee_shop` contains customers, products, orders and sales. Install the dataset once to query all four tables with SQL.

Authors build tables in a project and package the data and descriptions for distribution. FDL uses the [Data Package 2.0](https://datapackage.org/standard/data-package/) standard for the descriptor. A [release](/concepts/versioning) is a specific version of a dataset made available to readers.

## Which datapackage.json do I edit?

Edit the file at the project root. `fdl build` reads it and generates a second file for readers. You only maintain one definition.

| | [Project](/reference/project) | [Local release](/spec/) |
| --- | --- | --- |
| File | `datapackage.json` | `dist/datapackage.json` |
| Purpose | How to build the tables | How to open the finished tables |
| `resources` in the sample | Three CSV inputs | Four Iceberg tables |
| `main.sales` | `fdl:build` points to `models/sales.sql` | A resource points to Iceberg metadata |
| Sharing | Commit the definition and sources to Git | Distribute the descriptor with its referenced files |

The dataset name, version and descriptions carry over. Readers can query sales without running the publisher’s SQL. To correct a release, edit the project and build a new version.

## Table names in SQL

In the original project the sales table is `main.sales`. In a report that [installs the dataset](/guides/dependencies) as `cafe`, the same table has three name components.

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC
```

The report chooses the alias `cafe`. The dataset defines the schema `main` and the table `sales`. This lets the report [join tables from different datasets](/guides/join) even when their table names match.
