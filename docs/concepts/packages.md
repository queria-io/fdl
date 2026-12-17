---
title: Packages
---

A package groups tables and their descriptions under one name. The `coffee_shop` package contains customers, products, orders and sales. One release fixes all four tables together.

## Two files named datapackage.json

- In the project, [datapackage.json](/reference/project) tells FDL how to build the tables from files such as `data/orders.csv` and `models/sales.sql`.
- After a local build, [dist/datapackage.json](/spec/) tells readers how to open the resulting tables. Share the release with its referenced files. The descriptor alone contains no sales rows.

## Table names in SQL

In the original project the sales table is `main.sales`. In a report that [installs the package](/guides/dependencies) as `cafe`, the same table has three name components.

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC
```

The report chooses the alias `cafe`. The package defines the schema `main` and the table `sales`. This lets the report [join tables from different packages](/guides/join) even when their table names match.
