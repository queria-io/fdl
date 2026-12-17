---
title: FDL · Frozen Data Lake
---

FDL (Frozen Data Lake) builds static databases from CSV files and SQL models. Publish the data and viewer together on a static site so readers can open a URL and run SQL in their browsers.

[Build your first database with sample data](/getting-started)

## What happens when a reader has a new question?

You publish a chart ranking coffee shop drinks by revenue. A reader asks which drink sold the most cups.

Another chart would answer that question. Sharing the CSV files lets readers explore further, but they also need to know how to join orders to products and which version of the data you used.

## What is a static database?

In a [static database](/concepts/static-database), publishers serve files in open formats from object storage. A query engine embedded in the reader’s application searches and aggregates the data.

Publish one table with revenue and units sold, and readers can rank drinks by either measure in their browsers. You don't need to run a server to process their SQL.

## Share a sales table with FDL

Write the SQL that joins orders to products once. `fdl build` saves the result as `main.sales` and bundles it with the source tables and column descriptions in a versioned release.

Run `fdl export --site` to generate the viewer and dataset together. Readers can open the published page and use its SQL editor to rank drinks by units sold.

```sql
SELECT product, units, revenue
FROM main.sales
ORDER BY units DESC
```

In the [sample](/getting-started), Latte leads in revenue at $15, while Espresso leads in sales volume at four cups.

Readers can also [install the same dataset](/guides/dependencies) in another project, join it to their own tables and keep using the original version to reproduce the analysis after new sales data arrives.

## Where to start

- [Build a static site with sample data](/getting-started) or [use a dbt project](/guides/dbt).
- [Describe tables and columns](/guides/metadata) and [share a release](/guides/share).
- [Install and update a dataset](/guides/dependencies) or [join two datasets](/guides/join).
- [Learn how builds and releases work](/concepts/storage).
- [Open a dataset directly in DuckDB](/integrations/duckdb).
