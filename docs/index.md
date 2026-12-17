---
title: FDL · Frozen Data Lake
---

FDL (Frozen Data Lake) helps you build and version datasets and share them as [static databases](/concepts/static-database).

## Background

You can distribute files, offer an API, or let readers connect directly to a database. Each approach affects which queries readers can run and what infrastructure you need to operate.

## Problems

### Sharing files

- When importing CSV files, clients specify column types, date formats, and how to distinguish empty strings from `NULL`.
- When a table spans multiple files, clients have to select the right files and register them as a single table for SQL queries.
- Overwriting files one table at a time can expose a mix of old and new data during an update. To reproduce an analysis, clients also have to track which versions of the tables they used together.

### Sharing data through an API

- If the API lacks a filter, the publisher has to add a parameter or clients have to fetch extra rows and filter them locally.
- To join data from several paginated endpoints, clients have to handle pagination and retry failed requests.
- To keep response times predictable during traffic spikes, the publisher monitors database load and manages caching and rate limits.

### Direct database connections

Readers can write their own SQL against the tables you share. Your database executes their queries.

- You have to authenticate readers and manage permissions for tables and columns.
- Once the database reaches its connection limit, new clients cannot connect.
- Large joins and aggregations can slow down other workloads. You may need to monitor resource use, set query timeouts, or run a separate analytics environment.

## Solution

FDL lets you share the database itself. You build named tables with typed columns from CSV files or SQL models and version related tables together as one dataset.

FDL uses a [static database](/concepts/static-database) to separate file delivery from query execution. You put the files in a shared folder or object storage. Readers run SQL in their browsers or local DuckDB sessions.

Readers choose a version and join or aggregate tables by name without tracking individual files. They can change filters without asking you to extend an API, and their queries place no load on your source database.

## Getting Started

- [Build a static site with sample data](/getting-started) or [use a dbt project](/guides/dbt).
- [Describe tables and columns](/guides/metadata) and [share a release](/guides/share).
- [Install and update a dataset](/guides/dependencies) or [join two datasets](/guides/join).
- [Learn how builds and releases work](/concepts/storage).
- [Open a dataset directly in DuckDB](/integrations/duckdb).
