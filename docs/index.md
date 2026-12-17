---
title: FDL · Frozen Data Lake
---

FDL (Frozen Data Lake) turns CSV files and SQL models into a database you can share as files. Host it on a static site and anyone with access to the URL can run SQL in their browser.

[Build your first database with sample data](/getting-started)

## What happens when a reader has a new question?

You publish a chart ranking coffee shop drinks by revenue. A reader asks which drink sold the most cups.

Another chart would answer that question. Sharing the CSV files lets readers explore further, but they also need to know how to join orders to products and which version of the data you used.

## What is a static database?

A [static database](/concepts/static-database) packages data and table definitions from a point in time as files. The reader’s device runs the queries. The host only serves files, so you can share queryable data without operating a database server.

The data stays fixed for each release. Readers can ask as many different questions as they like.

## Share a sales table with FDL

Write the SQL that joins orders to products once. `fdl build` saves the result as `main.sales` and packages it with the source tables and column descriptions in a versioned release.

Run `fdl export --site` to generate the viewer and package together. Readers can open the published page and use its SQL editor to rank drinks by units sold.

```sql
SELECT product, units, revenue
FROM main.sales
ORDER BY units DESC
```

In the [sample](/getting-started), Latte leads in revenue at $15, while Espresso leads in sales volume at four cups.

Readers can also [install the same package](/guides/dependencies) in another project, join it to their own tables and keep using the original version to reproduce the analysis after new sales data arrives.

## Where to start

- [Build a static site with sample data](/getting-started) or [use a dbt project](/guides/dbt).
- [Describe tables and columns](/guides/metadata) and [share a release](/guides/share).
- [Install and update a package](/guides/dependencies) or [join two packages](/guides/join).
- [Learn how builds and releases work](/concepts/storage).
