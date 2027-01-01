---
title: Static Database architecture
description: How FDL combines Apache Iceberg v3, Data Package properties, and Parquet into a serverless static database and package manager for data.
---

FDL publishes analytical datasets as static files on HTTP storage. Readers query tables directly over HTTP `GET` and `Range` requests with no catalog server, query engine service, or database process to operate.

## Two open standards, one static layout

FDL builds on existing open specifications rather than inventing a proprietary binary format:

- **[Apache Iceberg](https://iceberg.apache.org/) v3** describes each table's schema, stable field IDs, Parquet file list, and position deletes. FDL also writes pre-rendered static JSON files under `rest/` that implement the read-only Iceberg REST Catalog endpoints, so engines such as DuckDB attach directly over HTTP.
- FDL uses [Data Package](https://datapackage.org/) properties for metadata. The table descriptor omits `path` and `data`, so it does not conform to the complete Data Resource specification.
- **Apache Parquet** stores the table rows, shared across versions without duplicating unchanged files.

```
                     ┌───────────────────────────────────────────┐
  Publisher (CI/CLI) │  fdl table add / check / publish          │
                     └─────────────────────┬─────────────────────┘
                                           │ S3 / R2 / GitHub Pages / Folder
                                           ▼
  ┌─────────────────────────────────────────────────────────────────────────┐
  │  Static Host (HTTPS + CDN)                                              │
  │                                                                         │
  │  datapackage.json          FDL version index                            │
  │  datapackage-<commit>.json Commit manifest (schema, files, docs)        │
  │  rest/<commit>/v1/         Static Iceberg REST endpoints                │
  │  catalog/<commit>/…        Apache Iceberg v3 table metadata             │
  │  tables/…                  Immutable Parquet data files (shared)        │
  │  assets/<sha256>           Documents, guides, row-referenced files      │
  │  profiles/<sha256>.json    Optional statistics and sample rows          │
  └──────────────┬──────────────────────────────────────────┬───────────────┘
                 │ Iceberg REST: tables                     │ HTTP GET: descriptions
                 ▼                                          ▼
     DuckDB, Icebird, Iceberg readers       Catalog sites, Data Package tools
```

Resolve relative document and asset paths from the host root alongside the manifest.

## Read tables through Iceberg

Resolve `latest` once with `fdl url` or the version list. Connect to `<url>/rest/<commit>` for all tables in that release. Each package with tables has one fixed Iceberg REST catalog per commit. Packages without tables have none.

The commit manifest describes the release and its dependencies. [Read table files and deletes through Iceberg](/guides/reading).

## A package manager for data, not Git for data

Data pipelines share more with software package management than with distributed source-code branching:

- **Automatic SemVer instead of branches and merges**: Every `fdl publish` diffs the new commit against the latest version and bumps the major, minor, or patch number automatically (`1.0.0` → `1.0.1` → `1.1.0` → `2.0.0`). Readers know from the version number whether existing queries stay compatible.
- Read fixed dependencies offline with `fdl list --json`.
- Revalidate `datapackage.json` to discover new releases. Cache fixed commits independently.
- **Inspectable diffs and safe rollback**: FDL borrows the parts of Git that help publishers work safely — `fdl status`, `fdl diff`, `fdl log`, and `fdl restore` (which publishes an earlier snapshot as a new version without rewriting history).

## Self-describing metadata and decoupled catalog rendering

Dataset documentation, column descriptions, licenses, column class URIs, and multilingual translations live in version-controlled source files (`datapackage.json`, `*.fdl.yml`, `*.fdl.md`) right next to the build scripts.

- `fdl check` validates schemas, column names, document links, and cross-table references before publishing.
- `fdl export` outputs normalized FDL metadata JSON (or a self-contained `datapackage.json` + `assets/<sha256>` bundle) standalone, even before data files exist (`--meta-only`).
- FDL core intentionally stops at normalized JSON and does not hard-code HTML templates. Downstream tools, static-site generators, and data portals consume the same JSON format from either a local `fdl export --out-dir` bundle or a live HTTPS host.

## Scope and boundaries

FDL focuses on **publishing, versioning, and describing analytical datasets** served as static files.

- **Well suited for**: Open data, reference tables, statistics, scheduled ETL outputs, derived datasets with upstream dependencies, and internal analytical tables shared across teams behind an HTTP auth proxy.
- **Not designed for**: High-frequency OLTP transactions, concurrent multi-writer database mutations, or sub-millisecond point lookups. When you need static point-lookup, full-text, or spatial indexes alongside analytical tables, pair FDL with a dedicated static index builder such as [static-db-builder](https://github.com/udus122/static-db-builder).
