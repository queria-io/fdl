---
title: Why FDL?
sidebar:
  order: 0
---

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

## Comparing sharing methods

| Method | What readers specify | Where queries run |
| --- | --- | --- |
| Individual files such as CSV | Files and import settings | Reader’s environment |
| Query API | Endpoint and parameters | API provider’s infrastructure |
| Direct database connection | Connection details and SQL | Source database |
| FDL | Dataset version and SQL | Reader’s environment |

## When to use FDL

- Publish [open data](/use-cases/open-data) on a schedule and let readers choose their own aggregations.
- Help teams reproduce an analysis using [the same version](/guides/dependencies) of related tables.
- Let readers filter data in their browsers on a [static site](/guides/site).

## When to use another approach

- If concurrent writers need to see updates immediately, use a transactional database.
- If readers have different row permissions, separate the data before distribution or enforce access through an API or database. Browser filters cannot restrict access to rows already delivered.
- If a query exceeds the reader’s bandwidth or memory budget, aggregate the data before publishing or run the query on a server.
