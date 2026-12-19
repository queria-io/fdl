---
title: ❄️ FDL — Frozen Data Lake
sidebar:
  label: Overview
---

FDL is a package manager for [datasets](/concepts/datasets).

Share the tables you prepared for an analysis as a read-only database. Others can use them in their own analyses and apps without repeating the same preparation work.

- Join datasets from different sources locally with SQL.
- Reuse a dataset’s full-text search index across apps.
- Pin a version to reproduce your results after the data changes.

![The creator prepares and shares a dataset that others can use directly for analysis or app development.](/overview.svg)

## Use a dataset

Try it with sales data from a coffee shop. After [installing FDL](/installation), run these commands in your project directory.

```sh
fdl install example/coffee_shop
fdl duckdb --ui
```

The first command adds `coffee_shop` from [queria.io](/integrations/queria). The second opens [DuckDB UI](/integrations/duckdb) with four tables already attached. You can query customers, products, orders and sales. To see revenue by product, run this query.

```sql
SELECT product, revenue FROM coffee_shop.main.sales ORDER BY revenue DESC;
```

In [Getting Started](/getting-started), you’ll add a second dataset with costs and join it with sales to calculate gross profit by product.

## Reproduce an analysis

FDL records each dataset’s version and source in [datapackage.lock](/guides/dependencies). If the shop corrects the sales figures, your project keeps using the original data until you update it.

To see how the correction affects gross profit, [install both versions under different names](/guides/install#compare-two-versions-of-a-dataset) and repeat the calculation for each.

## Share your own data

If the source terms allow, you can share the gross profit figures as a new dataset. Save the results as a CSV, [create a table](/guides/csv) and [document the calculation and currency](/guides/metadata). Others can use the figures without joining sales and costs again.

- [Host a site yourself](/guides/site) so readers can query the data in a browser without installing FDL.
- [Publish on queria.io](/guides/registry) so people can find the dataset in the catalog and install it by name.

In both cases, [SQL runs on the reader’s device](/concepts/standards), so you don’t need to maintain a query server.
