---
title: FDL
sidebar:
  label: Introduction
description: Publish versioned datasets as static Data Package 2.0 and Apache Iceberg v3 files over HTTP.
---

FDL publishes a dataset from any place that serves static files: an S3-compatible bucket behind a CDN, GitHub Pages, or a folder behind a web server. Readers query it over HTTP with an [Apache Iceberg](https://iceberg.apache.org/) reader such as DuckDB, or read the [Data Package 2.0](https://datapackage.org/) manifests and Parquet files directly without DuckDB. There is no server to run.

```
https://data.example.org/shop/
  datapackage.json                  the version list (Data Package 2.0 Data Catalog)
  datapackage-<commit>.json         what one commit holds: tables, files, descriptions, bounds
  catalog/<commit>/main.sales/metadata/v1.metadata.json
                                    Apache Iceberg v3 metadata of one table
  rest/                             static Iceberg REST catalog
  tables/…                          data files (Parquet)
  assets/<SHA-256>                  documents (such as README.md) and row-referenced assets
  profiles/<SHA-256>.json           a summary of each table
```

## What FDL does

- `fdl publish` commits changes from the dataset directory (if needed), uploads the files, writes Apache Iceberg v3 metadata and static REST endpoints, gives the commit a SemVer version number such as `1.2.0`, and makes it the latest
- `fdl commit` and `fdl push` let you freeze and upload a commit first when you want to inspect changes (`fdl diff`) before publishing or publish data and metadata separately
- `fdl dep`, `fdl lock`, `fdl update`, `fdl env`, and `fdl run` manage upstream dataset dependencies with SemVer ranges and a lockfile (`fdl-lock.json`)
- `fdl export` outputs normalized Data Package 2.0 metadata standalone, even before data files exist (`--meta-only`)

Readers can pin a version by its URL or lock it in `fdl-lock.json`. The host keeps each version until the publisher expires it with `fdl expire`. [Version numbers](/guides/versions) indicate the change: removing a table or column or changing a type raises the major version; adding a table or column or editing a description raises the minor version; a data-only change raises the patch version.

## Who it is for

FDL is meant for data that is published, read by many and written by few:

- open data and statistics that are released in versions
- datasets built from other versioned datasets with reproducible dependency locks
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
- [Versions](/guides/versions) covers version numbers, going back, and expiring versions
- [Reading](/guides/reading) covers DuckDB, lightweight Parquet/Data Package readers, and authenticated hosts
- [Dependencies](/guides/upstreams) manages upstream dataset versions with SemVer ranges and `fdl-lock.json`
- [Moving from FDL 0.x](/guides/migrating-from-v1) publishes an existing dataset in the FDL 2.0 layout
- [Specification](/spec/layout) defines the layout, metadata, dependencies, credentials, and conformance rules
- [Commands](/reference/cli) lists every command and environment variable
- [JSON Schemas for descriptions](/reference/descriptions) lists the v2 JSON Schemas and checks a set of files
