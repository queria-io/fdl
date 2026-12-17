---
title: FDL · Frozen Data Lake
---

FDL turns data files into a static database. Give each table a name and share a versioned package. Readers run SQL locally without a database server.

For example, an author gives `data/places.csv` the table name `main.places`. A reader [installs the package as geo](/guides/dependencies) and looks up a postal code.

```sql
SELECT town
FROM geo.main.places
WHERE postal_code = '0012345'
ORDER BY town
```

The author handles the CSV delimiter, header and column types when preparing the table. As long as the table name and columns stay the same, the query works even if the author moves the source file or changes its delimiter. Readers decide when to update.

## Where to start

- [Build your first package](/getting-started) from a CSV and check the result locally.
- [Build tables with dbt](/guides/dbt) using existing models and tests.
- [Describe your tables](/guides/metadata), [read a profile](/reference/profiles) and [export query results](/reference/storage).
- [Share a release](/guides/share) with a colleague or serve it over HTTP.
- [Install a dependency](/guides/dependencies) and decide when to accept corrections.
- [Join two packages](/guides/join) using local names.

## What travels with the data

FDL uses DuckDB to build and update tables in DuckLake. A release fixes one DuckLake snapshot and publishes the resulting tables as Apache Iceberg. Readers open `datapackage.json` and never need the working catalog.

A project contains your inputs and build instructions. A build can write data directly to a [remote store](/reference/storage) or produce a local package in `dist/`. Its descriptor lists the tables and files that belong together. Sharing a particular version makes it a release. Editing the project leaves existing releases intact.

Look up [commands](/reference/cli) and [datapackage.json](/reference/project). For other tools that read or write FDL packages, see the [package format](/spec/) and [lock file](/spec/lock).
