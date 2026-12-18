---
title: Why FDL?
sidebar:
  order: -3
---

People using the same data often need different columns, filters and calculations. Publishers have to decide how much of that work to do before distributing the data.

Files give readers the freedom to analyze data locally, but each reader has to import and prepare it. An API or a shared database can do more of that work for readers, but the publisher has to keep processing their requests.

## What makes data distribution difficult?

### Files leave each reader to prepare the data

Publishing a CSV can be as simple as putting it on a website. To combine several files, each reader has to align column types and identify the keys to join on. When files change on different schedules, readers also need to work out which versions belong together.

Publishers can save readers time by offering several formats and precomputed summaries. Each correction to the source data then requires the publisher to regenerate and check every affected file.

### APIs limit what readers can request

A search API works well for retrieving a few matching records. If it doesn’t support a particular calculation, readers need the underlying records to run it locally. A limit on results per request can mean many round trips.

If the API doesn’t expose the records they need, readers have to ask the publisher to extend it.

### Direct database access puts the workload on the publisher

Readers can join tables and run their own calculations in SQL. Those queries run on the publisher’s database, where several large queries can slow down other readers.

The publisher has to manage access and provision enough capacity to handle demand.

## FDL distributes tables so readers can query them locally

Publishers [prepare the data](/guides/scripts) before distribution, handling common tasks such as aligning column types and removing duplicates. They group related tables and column descriptions into a [dataset](/concepts/datasets) and publish a version.

Readers open the tables in a browser or [DuckDB](/integrations/duckdb) and run SQL on their own devices. They can [join tables across datasets](/guides/join) or select the rows and columns they need and [export the results as CSV or JSON](/reference/storage).

This is how a [static database](/concepts/static-database) works. Publishers pay to build, store and serve files without having to run a server for readers’ SQL queries.

## When to use FDL

FDL works well when you publish data on a schedule and many readers want to search or aggregate it in different ways.

- [Open data](/use-cases/open-data) can serve people browsing online and people querying the same tables in analysis tools.
- [Static sites](/use-cases/search) can serve data alongside the site and let visitors filter it in the browser.
- [Teams sharing data](/use-cases/internal-catalog) can reproduce an analysis after an update by selecting a [previous version](/guides/dependencies) that the publisher has retained.

## When to use another approach

- If concurrent writers need to see updates immediately, use a transactional database.
- If readers have different row permissions, separate the data before distribution or enforce access through an API or database. Browser filters cannot restrict access to rows already delivered.
- If a query exceeds the reader’s bandwidth or memory budget, aggregate the data before publishing or run the query on a server.
