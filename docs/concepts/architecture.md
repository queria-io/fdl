---
title: Static Database architecture
description: How FDL combines Apache Iceberg v3, Data Package 2.0, and Parquet into a serverless static database and package manager for data.
---

FDL publishes analytical datasets as static files on HTTP storage. Readers query tables directly over HTTP `GET` and `Range` requests with no catalog server, query engine service, or database process to operate.

## Two open standards, one static layout

FDL builds on existing open specifications rather than inventing a proprietary binary format:

- **[Apache Iceberg](https://iceberg.apache.org/) v3** describes each table's schema, stable field IDs, Parquet file list, and position deletes. FDL also writes pre-rendered static JSON files under `rest/` that implement the read-only Iceberg REST Catalog endpoints, so engines such as DuckDB attach directly over HTTP.
- **[Data Package 2.0](https://datapackage.org/)** describes the dataset catalog (`datapackage.json`), each commit manifest (`datapackage-<commit>.json`), column descriptions, licenses, multilingual translations, entities, relations, and attached documents.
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
  │  datapackage.json          Version list (Data Package 2.0 Data Catalog) │
  │  datapackage-<commit>.json Commit manifest (schema, bounds, docs)       │
  │  rest/                     Static Iceberg REST endpoints                │
  │  catalog/<commit>/…        Apache Iceberg v3 table metadata             │
  │  tables/…                  Immutable Parquet data files (shared)        │
  │  assets/<sha256>           Documents, guides, row-referenced files      │
  │  profiles/<sha256>.json    Table previews and column statistics         │
  └──────────────┬──────────────────────────────────────────┬───────────────┘
                 │ Iceberg REST: tables                     │ HTTP GET: descriptions
                 ▼                                          ▼
     DuckDB, Icebird, Iceberg readers       Catalog sites, Data Package tools
```

Because `datapackage-<commit>.json` sits at the host root alongside `tables/` and `assets/`, relative paths resolve directly in standard Data Package 2.0 tools without rewriting URLs or running a proxy.

## Read tables through Iceberg

The static Iceberg REST catalog is the one supported way to read tables. Attach to `<url>/rest` for the latest version or `<url>/rest/<commit>` for a pinned one, from DuckDB, from JavaScript with a library such as Icebird, or from another reader of Iceberg format version 3. Iceberg readers apply deleted rows, follow renamed columns by field ID, and skip files that cannot match a condition.

The commit manifest `datapackage-<commit>.json` is for descriptions, versions, and dependencies. A table has the Data Package `path` property only when its Parquet files can be read as they are, for tools such as Frictionless. See [Reading](/guides/reading) for working examples.

## A package manager for data, not Git for data

Data pipelines share more with software package management than with distributed source-code branching:

- **Automatic SemVer instead of branches and merges**: Every `fdl publish` diffs the new commit against the latest version and bumps the major, minor, or patch number automatically (`1.0.0` → `1.0.1` → `1.1.0` → `2.0.0`). Readers know from the version number whether existing queries stay compatible.
- **Declarative dependencies and a lockfile**: Just like `package.json` and `package-lock.json`, a dataset declares upstream datasets with SemVer ranges (`^1.0.0`) in `datapackage.json` and pins exact versions, commit IDs, and SHA-256 hashes in `fdl-lock.json`. `fdl lock --verify` guarantees reproducible builds in CI, and `fdl run` injects pinned endpoints as environment variables.
- **Immutable snapshots with content deduplication**: Each published commit is immutable (`Cache-Control: max-age=31536000, immutable`). Only `datapackage.json` and the `/rest` latest pointer change on publish, so CDNs cache table data and metadata aggressively.
- **Inspectable diffs and safe rollback**: FDL borrows the parts of Git that help publishers work safely — `fdl status`, `fdl diff`, `fdl log`, and `fdl restore` (which publishes an earlier snapshot as a new version without rewriting history).

## Self-describing metadata and decoupled catalog rendering

Dataset documentation, column descriptions, licenses, entities, relations, and multilingual translations live in version-controlled source files (`datapackage.json`, `*.fdl.yml`, `*.fdl.md`) right next to the build scripts.

- `fdl check` validates schemas, column names, document links, and cross-table references before publishing.
- `fdl export` outputs normalized Data Package 2.0 JSON (or a self-contained `datapackage.json` + `assets/<sha256>` bundle) standalone, even before data files exist (`--meta-only`).
- FDL core intentionally stops at normalized JSON and does not hard-code HTML templates. Downstream tools, static-site generators, and data portals consume the same JSON format from either a local `fdl export --out-dir` bundle or a live HTTPS host.

## Scope and boundaries

FDL focuses on **publishing, versioning, and describing analytical datasets** served as static files.

- **Well suited for**: Open data, reference tables, statistics, scheduled ETL outputs, derived datasets with upstream dependencies, and internal analytical tables shared across teams behind an HTTP auth proxy.
- **Not designed for**: High-frequency OLTP transactions, concurrent multi-writer database mutations, or sub-millisecond point lookups. When you need static point-lookup, full-text, or spatial indexes alongside analytical tables, pair FDL with a dedicated static index builder such as [static-db-builder](https://github.com/udus122/static-db-builder).
