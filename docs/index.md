---
title: FDL · Frozen Data Lake
---

FDL (Frozen Data Lake) helps you build and version datasets and share them as [static databases](/concepts/static-database).

## Background

### File distribution leaves ingestion to each client

- When importing CSV files, clients specify column types, date formats, and how to distinguish empty strings from `NULL`.
- When a table spans multiple files, clients have to select the right files and register them as a single table for SQL queries.
- Overwriting files one table at a time can expose a mix of old and new data during an update. To reproduce an analysis, clients also have to track which versions of the tables they used together.

### Query APIs put the workload on the publisher

- If the API lacks a filter, the publisher has to add a parameter or clients have to fetch extra rows and filter them locally.
- To join data from several paginated endpoints, clients have to handle pagination and retry failed requests.
- To keep response times predictable during traffic spikes, the publisher monitors database load and manages caching and rate limits.

## Share the database itself with FDL

With FDL, publishers define column types and table names and distribute related tables as one dataset. Readers select a version, open the dataset, and join or aggregate tables by name in SQL without knowing how the files are organized.

Publishers put the files in a shared folder or object storage. Queries run in the reader’s browser or local DuckDB session. Readers can change filters and calculations without asking the publisher to extend an API or run a query server.

[Build your first dataset with sample data](/getting-started)

## Where to start

- [Build a static site with sample data](/getting-started) or [use a dbt project](/guides/dbt).
- [Describe tables and columns](/guides/metadata) and [share a release](/guides/share).
- [Install and update a dataset](/guides/dependencies) or [join two datasets](/guides/join).
- [Learn how builds and releases work](/concepts/storage).
- [Open a dataset directly in DuckDB](/integrations/duckdb).
