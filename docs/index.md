---
title: FDL · Frozen Data Lake
---

FDL (Frozen Data Lake) helps you build and version datasets and distribute them as [static databases](/concepts/static-database).

## The challenge of sharing data

Suppose you send out a product catalog and an order history as CSV files every month. Readers also need to know which columns join the tables and whether prices include tax.

When you send a correction to last month’s orders, which product catalog goes with it? Anyone reproducing last month’s report also needs to know which pair of files you used before the correction.

## Share tables and descriptions together

With FDL, you distribute the catalog, orders, and descriptions of the tables and columns as one dataset. Run `fdl build` to create tables from CSV files or SQL models, then use `fdl push` to share each version through a shared folder or object storage.

When you correct an order, release a new version. Readers can use the original version for last month’s report and adopt the correction for the next one. They can choose a single dataset version instead of matching individual files by hand.

[Build your first dataset with sample data](/getting-started)

## Where to start

- [Build a static site with sample data](/getting-started) or [use a dbt project](/guides/dbt).
- [Describe tables and columns](/guides/metadata) and [share a release](/guides/share).
- [Install and update a dataset](/guides/dependencies) or [join two datasets](/guides/join).
- [Learn how builds and releases work](/concepts/storage).
- [Open a dataset directly in DuckDB](/integrations/duckdb).
