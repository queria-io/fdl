---
title: FDL
sidebar:
  label: Introduction
description: Publish versioned analytical datasets as static FDL descriptors and Apache Iceberg v3 files — queryable over HTTP with DuckDB and other Iceberg readers.
---

FDL is a data package manager. Publish tables and files together as one release, then pin that release in another project.

| Goal | Start here |
| --- | --- |
| Query published data with SQL | [Add a dependency](/guides/upstreams) → `fdl install` |
| Reproduce a build | [Verify the lock](/spec/dependencies) → `fdl install --frozen` |
| Package a CSV file | [Getting started](/getting-started) → `fdl init`, `fdl add`, `fdl publish` |
| Keep historical releases while changing formats | [Identify the host layout](/guides/migrating-release-history) |

Any HTTP host that serves static files can distribute a package. Read tables with [Apache Iceberg](https://iceberg.apache.org/) clients. FDL manifests use [Data Package](https://datapackage.org/) properties to describe the package and list its dependencies.

## Why FDL

- **Zero-server Static Database**: Every published version is immutable static files (Parquet + Apache Iceberg v3 + static REST endpoints + FDL metadata). Readers only need HTTP `GET` and `Range` requests, and CDNs cache versioned files indefinitely.
- **One way to read tables**: Each version with tables has a static Iceberg REST catalog. Attach it in DuckDB, or read it with an Iceberg library in a browser or Cloudflare Worker.
- **Package manager workflow for data**: `fdl publish` diffs schema and data changes to bump SemVer versions automatically (`1.0.0` → `1.0.1` → `1.1.0` → `2.0.0`). Downstream datasets declare upstream dependencies with SemVer ranges in `datapackage.json` and pin exact commits and SHA-256 hashes in `fdl-lock.json`.
- **Self-describing metadata catalog**: Author table and column descriptions, multilingual translations, licenses, column class URIs, and Markdown guides next to your build code. Validate with `fdl check` and export JSON standalone with `fdl export`.
- **Public or private hosts**: Serve open data publicly or put private datasets behind any HTTP authentication proxy (Cloudflare Access, OAuth 2.0 / OIDC, API keys) without writing credentials into manifests or lockfiles.

## Published host layout

```
https://data.example.org/shop/
  datapackage.json                  Version list (FDL)
  datapackage-<commit>.json         Commit manifest (tables, files, descriptions)
  releases/<version>.json           Durable release record
  catalog/<commit>/main.sales/metadata/v1.metadata.json
                                    Apache Iceberg v3 table metadata
  rest/<commit>/v1/                 Static Iceberg REST Catalog endpoints
  tables/…                          Immutable Parquet data files (shared across versions)
  assets/<SHA-256>                  README.md, table guides, and row-referenced assets
  profiles/<SHA-256>.json           Optional table previews and statistics
```

## Five commands to publish and query

```sh
mkdir shop && cd shop
fdl init
fdl add ../sales.csv
fdl host add
fdl publish -m "First sales"
```

Serve only `site` using an HTTP server supporting byte ranges. With Caddy installed, run the first command, then resolve the latest release in another terminal.

```sh
caddy file-server --root site --listen 127.0.0.1:8000
# In another terminal:
fdl url
```

## Who FDL is for

FDL is designed for datasets that are published as snapshots, read by many consumers, and updated by a single publisher or scheduled pipeline:

- Open data portals, government statistics, and reference tables published in citable versions
- Derived datasets built reproducibly from versioned upstream datasets via `fdl-lock.json`
- Scheduled ETL or dbt outputs served over HTTPS without running a warehouse or catalog server
- Private analytical datasets shared across teams behind an HTTP auth gateway

FDL does not process concurrent OLTP transactions. When two publishers race to publish the same version number, conditional writes ensure one succeeds and the other retries with the next number.

## Explore the documentation

### Concepts
- [Static Database architecture](/concepts/architecture) — how Iceberg v3, FDL metadata, Parquet, and SemVer lockfiles fit together

### Hands-on
- [Getting started](/getting-started) — publish a CSV from an empty folder and query it in DuckDB
- [Census tutorial](/tutorials/census) — publish two tables across five versions, inspect diffs, and restore an earlier version

### Guides
- [Publishing](/guides/publishing) — `fdl init` through `fdl publish`, S3/R2 hosts, and incremental DuckLake builds
- [Metadata and catalog authoring](/guides/metadata) — `datapackage.json`, `*.fdl.yml` / `*.fdl.md`, multilingual docs, licenses, column classes, and `fdl export`
- [Private hosts and authentication](/guides/authentication) — auth proxies, `credentials.toml`, CI tokens, and authenticated DuckDB queries
- [Reading](/guides/reading) — DuckDB, JavaScript, Data Package tools, and table profiles
- [Dependencies](/guides/upstreams) — SemVer ranges, `fdl-lock.json`, `fdl install --frozen`, and `fdl update`
- [Versions](/guides/versions) — automatic SemVer, `fdl diff`, `fdl restore`, `fdl host expire`, and `fdl host repair`
- [Geometry and asset columns](/guides/geometry-and-assets) — Iceberg v3 geometry and row-referenced files
- [Publish a dbt model](/guides/dbt) — publish DuckLake tables built by dbt
- [Publish on GitHub Pages](/guides/github-pages) — automated daily publishing with GitHub Actions
- [Migrate releases at the same URL](/guides/migrating-release-history) — for indexes containing `fdl:version`
- [Moving from FDL 0.50.x](/guides/migrating-from-v1) — adopt the current layout on an existing host without copying data files

### Specification and reference
- [Specification](/spec/layout) — normative host layout, metadata normalization, dependencies, and credentials rules
- [Commands](/reference/cli) — every CLI command, flag, and environment variable
- [JSON Schemas for descriptions](/reference/descriptions) — all six v2 JSON Schemas and validation examples
