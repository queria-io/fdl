---
title: FDL · Frozen Data Lake
---

FDL (Frozen Data Lake) helps you build and version datasets and share them as [static databases](/concepts/static-database).

## Every new set of files means more work for readers

In your database, you can query tables by name. When you export those tables as separate CSV files, each reader has to check the column types and work out which columns to join before they can run the same queries.

With every update, readers also have to track which files belong together and which ones they used for their last analysis.

## Share the database itself

With FDL, you define column types, join tables, and calculate summaries once. You can distribute the resulting tables alongside the originals as one dataset. Readers can open it and run SQL using the same table names you use.

Each version covers the entire dataset. Selecting a previous version brings back all the tables used in that analysis.

A shared folder or object storage can host the files. Queries run in each reader’s browser or local DuckDB session, so you can share the database without running a database server or building an API for each calculation.

[Build your first dataset with sample data](/getting-started)

## Where to start

- [Build a static site with sample data](/getting-started) or [use a dbt project](/guides/dbt).
- [Describe tables and columns](/guides/metadata) and [share a release](/guides/share).
- [Install and update a dataset](/guides/dependencies) or [join two datasets](/guides/join).
- [Learn how builds and releases work](/concepts/storage).
- [Open a dataset directly in DuckDB](/integrations/duckdb).
