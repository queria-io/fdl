---
title: Why FDL?
sidebar:
  order: 0
---

## Background

Suppose several teams use a dataset you publish every week. A correction comes in for last week’s data. Which files do you replace? Which totals need recalculating? Can you still reproduce the figures in a report you already sent?

Sharing data over time means keeping track of which inputs went into a calculation, how it ran, and when each team adopted a correction.

## Problems

### Different readers need different formats

Spreadsheet users may want CSV, application developers JSON, and analysts Parquet. If you publish a separate copy for each format, every correction means regenerating the copies and checking that they agree.

### Teams repeat the same preparation and aggregation every week

When each week arrives as a separate CSV, a monthly report starts with selecting files, parsing dates and numbers, and joining tables. If each team implements these steps independently, small differences in how they handle duplicates or missing values can change the totals.

### Filenames leave the authoritative copy in doubt

Neither `data_final.csv` nor `data_final_v2.csv` tells you which file the publisher approved or which one went into last week’s report. Overwriting the file at a stable URL can make the original data unavailable.

### Hosting ad hoc queries can be expensive

When a search API lacks a filter, the publisher has to extend the API or readers have to fetch the underlying records and recalculate totals. Direct database access gives readers more freedom, but concurrent aggregations consume CPU and memory on the publisher’s infrastructure.

Even if a read-only dataset changes once a week, keeping a database available around the clock can incur compute costs during idle periods. Publishers also have to monitor connections and respond to outages.

## Solution

FDL groups related tables into a [dataset](/concepts/datasets). Publishers and readers can refer to the same data by dataset name and version.

### Share the calculations

Define column types and common aggregations in SQL or [dbt models](/guides/dbt) and reuse them in each weekly build. Publish summary tables alongside the underlying records so readers can use the totals directly or calculate their own.

### Export different formats from one release

Readers select rows and columns by table name and [use their own tools to export CSV, JSON, or Parquet](/reference/storage). The publisher maintains one authoritative release across formats.

### Version the dataset

Keep `1.0.0` available and publish the correction as `1.0.1`. Readers can rerun the same SQL against `1.0.0` recorded in [datapackage.lock](/spec/lock), then [update the dependency](/guides/dependencies) to compare the corrected figures.

### Run SQL on the reader’s device

FDL distributes the dataset as a [static database](/concepts/static-database). A browser or local DuckDB session reads the files and runs SQL. Publishers can serve readers without operating a database server for their queries. Building, storing, and delivering the files still incur costs.

## Comparing sharing methods

| Method | Changing a calculation | What you need to reproduce a result |
| --- | --- | --- |
| Individual files | Import the files and recalculate locally | Original files, import settings, and calculation steps |
| Search API | Change parameters, extend the API, or recalculate locally | Saved response or a request that targets historical data |
| Direct database access | Run SQL on the server | Original database snapshot and SQL |
| FDL | Query named tables locally | Retained release, its version, and SQL |

## When to use FDL

### Add search to a static documentation site without running a search server

A reader can find every setup article with “printer” in the title and open the matching pages. To build this [manual search](/use-cases/search), publish a table of titles, categories, and URLs alongside the site. The browser filters the rows, so you can skip the search API and the always-on database.

### Publish once for residents and researchers

When a city publishes its [public library directory](/use-cases/open-data), residents can find branches in their district from a browser. Researchers can join the same directory with population data to calculate branches per 10,000 residents. The city can support both uses without preparing a new summary for each research question.

### Collaborate with partners without granting access to your internal database

Use [existing dbt models](/guides/dbt) to build monthly summaries approved for sharing and distribute them through a restricted folder. Partners can join the tables with their own data without setting up dbt. By referencing [the same release](/guides/dependencies), both teams can check the figures from a meeting even after next month’s update.

## When to use another approach

- If concurrent writers need to see updates immediately, use a transactional database.
- If readers have different row permissions, separate the data before distribution or enforce access through an API or database. Browser filters cannot restrict access to rows already delivered.
- If a query exceeds the reader’s bandwidth or memory budget, aggregate the data before publishing or run the query on a server.
