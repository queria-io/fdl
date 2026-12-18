---
title: FDL · Frozen Data Lake
sidebar:
  label: Overview
---

FDL (Frozen Data Lake) is a tool for sharing data and analyzing it locally. You can package related tables and their descriptions as a dataset and publish it with a version number.

Suppose you want to analyze sales at a coffee shop. The shop can publish its orders, product list and sales totals as one [dataset](/concepts/datasets). You can start with the totals and look up individual orders when you need the details.

As a package manager for datasets, FDL tracks which datasets and versions each project uses.

## Use a published dataset

After [installing FDL](/installation), run these commands in an empty directory.

```sh
fdl install example/coffee_shop
fdl duckdb --ui
```

The first command adds the `coffee_shop` dataset from [queria.io](/integrations/queria) to your project. The second opens [DuckDB](/integrations/duckdb) in your browser with four tables ready to query in SQL — customers, products, orders and sales.

In [Getting Started](/getting-started), you’ll add a second dataset with costs and join it with sales to calculate gross profit by product.

## Reproduce an analysis

If the shop corrects an order and publishes a new version, you can still run last month’s report against the original data.

To see how the correction affects the totals, [install both versions under different names](/guides/install#compare-two-versions-of-a-dataset) and compare the results of the same query.

## Share your own data

The shop can [create a dataset from CSV files](/guides/create) and [document its tables and columns](/guides/metadata). For example, a description of the revenue column can tell readers which currency the shop uses and whether the amounts include tax.

- [Publish on queria.io](/guides/registry) so people can find the dataset in the catalog and install it by name.
- [Host a site yourself](/guides/site) so anyone with access to the URL can browse and query the data in a browser without installing FDL.

In both cases, SQL runs on the reader’s device. The publisher serves files and has no query server to maintain. This is how a [static database](/concepts/static-database) works.

## Learn more

- [Why FDL?](/why-fdl) — How FDL compares with sharing CSV files or serving data through an API
- [Vision](/vision) — How others can build on the data you prepare
- [Architecture](/concepts/standards) — How a local SQL query reads published data
