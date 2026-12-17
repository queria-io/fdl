---
title: Datasets
---

A dataset groups related tables and their descriptions under one name. For example, `coffee_shop` contains customers, products, orders and sales. Install the dataset once to query all four tables with SQL.

Authors build tables in a project and package the data and descriptions for distribution. FDL uses the [Data Package](https://datapackage.org/standard/data-package/) standard for the descriptor. A [release](/concepts/versioning) is a specific version of a dataset made available to readers.

## Two files named datapackage.json

- In the project, [datapackage.json](/reference/project) tells FDL how to build the tables from files such as `data/orders.csv` and `models/sales.sql`.
- After a local build, [dist/datapackage.json](/spec/) tells readers how to open the resulting tables. Share the release with its referenced files. The descriptor alone contains no sales rows.

## Table names in SQL

In the original project the sales table is `main.sales`. In a report that [installs the dataset](/guides/dependencies) as `cafe`, the same table has three name components.

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC
```

The report chooses the alias `cafe`. The dataset defines the schema `main` and the table `sales`. This lets the report [join tables from different datasets](/guides/join) even when their table names match.
