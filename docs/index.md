---
title: FDL · Frozen Data Lake
---

FDL (Frozen Data Lake) helps you build and version datasets and share them as [static databases](/concepts/static-database).

## Different teams report different sales totals from the same CSV files

In your database, you can query the sales table to see revenue by product. If you share a product catalog and an order history as CSV files, each team has to reconstruct that sales table first.

Should product code `0012` keep its leading zeros? Which columns link orders to products? Do canceled orders count toward sales? Teams that answer these questions differently can report different totals from the same files.

## Share the database itself

With FDL, you define the column types and the rules for calculating sales. You publish the product catalog, order history, and sales table as one dataset. Everyone can query the sales table you built directly with SQL.

A shared folder or object storage can host the files. Queries run in each reader’s browser or local DuckDB session, so you can share the database without running a database server or building an API for each calculation.

When you correct an order, publish a new version of the dataset. Readers can select the version they used for last month’s report to reopen all three tables together.

[Build your first dataset with sample data](/getting-started)

## Where to start

- [Build a static site with sample data](/getting-started) or [use a dbt project](/guides/dbt).
- [Describe tables and columns](/guides/metadata) and [share a release](/guides/share).
- [Install and update a dataset](/guides/dependencies) or [join two datasets](/guides/join).
- [Learn how builds and releases work](/concepts/storage).
- [Open a dataset directly in DuckDB](/integrations/duckdb).
