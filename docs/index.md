---
title: FDL
sidebar:
  label: Introduction
description: Publish a dataset as static files that Apache Iceberg readers query over HTTP.
---

FDL publishes a dataset from any place that serves static files: a bucket behind a CDN, or a folder behind a web server. Readers query it over HTTP with a standard [Apache Iceberg](https://iceberg.apache.org/) reader such as DuckDB. There is no server to run.

```
https://data.example.org/shop/
  datapackage.json                  the version list
  commits/<commit>.json             what one commit holds: tables, files, descriptions
  catalog/<commit>/main.sales/metadata/v1.metadata.json
                                    Iceberg metadata of one table
  tables/…                          data files (Parquet)
  assets/<SHA-256>                  documents, such as README.md
  profiles/<SHA-256>.json           a summary of each table
```

FDL 2 is a preview. The commands and the files on the host can still change between releases.

## What FDL does

- `fdl commit` freezes the tables and their descriptions into an immutable commit
- `fdl push` copies the commit to a host and writes Iceberg metadata for every table
- `fdl publish` gives the commit a version number, such as `1.2.0`, and makes it the latest. It pushes the commit first if the host does not have it

Readers can pin a version by its URL. The host keeps it until the publisher expires or withdraws it. [Version numbers](/guides/versions) indicate the change. By default, removing a table or column or changing a type raises the major version. Adding a table or column or editing a description raises the minor version. A data-only change raises the patch version.

## Who it is for

FDL is meant for data that is published, read by many and written by few:

- open data and statistics that are released in versions
- a dataset that a scheduled job rebuilds and publishes
- a dataset whose readers need to cite the exact version they used

FDL publishes snapshots and does not process database transactions. When two publishers try to use the same version number, one gets it. The other reads the list again and chooses the next number.

## How the documentation is organized

- [Getting started](/getting-started) publishes a CSV file from an empty folder and reads it with DuckDB
- The [tutorial](/tutorials/census) publishes two tables, updates them over five versions and undoes a mistake
- [Publishing](/guides/publishing) covers each step from `fdl init` to `fdl publish`, hosts on S3-compatible storage and descriptions
- [Geometry and asset columns](/guides/geometry-and-assets) shows how to publish shapes and files referenced by rows
- [Publish a dbt model](/guides/dbt) imports a model and its descriptions
- [Publish on GitHub Pages](/guides/github-pages) updates a public dataset every day with GitHub Actions
- [Versions](/guides/versions) covers version numbers, going back, and deleting the data of versions
- [Reading](/guides/reading) covers the latest and pinned versions in DuckDB
- [Upstream datasets and mirrors](/guides/upstreams) copies a version and records the inputs to a build
- [Moving from FDL 0.x](/guides/migrating-from-v1) publishes an existing dataset in the new layout
- [Layout](/spec/layout) lists the files on a host
- [Commands](/reference/cli) lists every command
- [JSON Schemas for descriptions](/reference/descriptions) lists the definitions and checks a set of files
