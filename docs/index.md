---
title: FDL · Frozen Data Lake
---

FDL (Frozen Data Lake) helps you build and version datasets and distribute them as [static databases](/concepts/static-database).

## Every team repeats the same work to prepare your CSV files

Suppose you send a product catalog and an order history to three teams every month. Before any team can calculate sales, it has to import product codes as text to preserve leading zeros, then join the two tables on that code.

What if you could do that work once and give every team a sales table they could query immediately?

## Distribute a database as files

With FDL, you define the column types and write the SQL that joins orders to products. Run `fdl build` to create a dataset containing both source tables and the resulting sales table.

Use `fdl push` to distribute the dataset through a shared folder or object storage. Each team can query the sales table by name in DuckDB on their own machines. You don’t need to run a database server.

When you correct an order, release a new version of the dataset. Each team can reproduce last month’s report with the original version and use the correction for the next one.

[Build your first dataset with sample data](/getting-started)

## Where to start

- [Build a static site with sample data](/getting-started) or [use a dbt project](/guides/dbt).
- [Describe tables and columns](/guides/metadata) and [share a release](/guides/share).
- [Install and update a dataset](/guides/dependencies) or [join two datasets](/guides/join).
- [Learn how builds and releases work](/concepts/storage).
- [Open a dataset directly in DuckDB](/integrations/duckdb).
