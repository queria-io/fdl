# FDL CLI 0.51 design

Files imported with `fdl add --files` are discoverable in the Iceberg table `fdl.resources` (#103). Reference its `name` with a foreign key. Its live rows and explicit file resources jointly define which objects a version retains.

[日本語](overview.ja.md) · [Design decisions](decisions.md)

> See [the package design](package-core.md) for the target of decision #72 and the work remaining in the current CLI.

For authenticated dependencies, the Python connection uses DuckDB's Iceberg scanner and scoped HTTP range reads (decision 101). dbt uses that connection and the external CLI reads the same ranges over loopback (decision 102).

FDL CLI 0.51 distributes datasets from any place that serves static files. A distribution can be read with HTTP GET and Range requests alone, and standard Apache Iceberg readers can query it with SQL. This page summarizes only what the [design decisions](decisions.md) have settled. Numbers in parentheses refer to those decisions.

A dataset starts at 1.0.0 by default or 0.1.0 with `publish --minor`. In 0.x, breaking changes automatically raise the minor version until an explicit `publish --major` (#81).

The CLI moves to 1.0.0 after one calendar month without a breaking public API change, starting with 0.51.0. Each published breaking change restarts that month (#76).

Persist dependencies as URL and version objects. Preserve pinned release identity. Table replacement requires `--replace` (decision 97).

Decision 99 defines CLI exit codes, type inference, public URLs and authentication scope.

## Goals

1. Distribute datasets as Apache Iceberg tables so that the many tools that read Iceberg can read them
2. Use Iceberg v3 for tables and reuse Data Package properties for descriptions where their meaning fits (#72)
3. Keep FDL simple: no data production, no branches or merge, no notifications
4. Follow a packaging lifecycle like npm: commit, push and publish, semver versions, and users choosing a fixed version, a compatible range or the latest. Users can record the versions they use in a lock file
5. Let anyone distribute from any place that serves static files, starting with Queria's datasets
6. Give readers a pinned static Iceberg REST catalog URL so they can read tables without fetching the Data Package manifest (#69, #71)

## Standards and tools

| Adopted | Used for |
| --- | --- |
| Apache Iceberg v3 (with Puffin deletion vectors) | Tables that readers query |
| Data Package properties | Descriptive fields in FDL commit manifests (#72) |
| Data Package data catalog (`profile: data-package-catalog`) | Version lists and registry listings |
| Parquet | Data files |
| Semantic Versioning | Version numbers and ranges |
| SHA-256 (`sha256:` prefix) | `hash` of files and manifests |
| UUIDv7 | Commit IDs |
| HTTP GET, Range and ETag | Reading from hosts and detecting updates |
| Python 3.11 or later, DuckDB 2.x | Implementation (#77) |
| DuckDB and Icebird | Reference readers used for verification |

Not adopted: DCAT 3 and CKAN compatibility, ResourceSync, DuckLake as a distribution format (it is read as input, and a copy is kept for the next build, #18, #57), and a running Iceberg REST Catalog server (its responses are static files).

## Overview

![Sources and data become a commit, which is pushed to a host and listed in the version list by publish. A registry reads the version list](lifecycle.png)

1. DuckLake owns working tables. `fdl add` imports CSV, JSON and Parquet into that catalog. Each commit freezes Iceberg metadata (#80). Large files may be written directly to the host (#16)
2. `fdl commit` freezes the descriptor, Iceberg snapshots and writer recovery record after checking descriptions and keys.
3. `fdl push`: uploads the commit to a host and generates Iceberg metadata with that host's URL. A pushed commit can be read only by its ID (#2, #14)
4. `fdl publish <commit>`: gives a pushed commit a semver number and adds it to the version list. Data is not uploaded again (#14, #15)

A commit is checked before publishing by reading it by ID. Approval is a feature of the host or the registry, not of FDL (#18). For daily automatic updates, CI runs commit, push and publish in sequence.

## History

History is a single line of commits that follow their parents. To fix an older version, a commit can take an older commit as its parent. FDL has no named branches, merge, clone or pull (#13). A commit represents the whole content at that point, so an older commit can be published while newer ones stay unpublished.

Like a Git commit, a commit records its time, author and message. It also keeps the HEAD of the source repository in `fdl:gitHead` (#43).

## Sources

The whole dataset is described in the source datapackage.json (#30). Each table is described in `<table>.fdl.yml`, or in `<table>.fdl.md` whose front matter has the same keys and whose body is the table's guide. The vocabulary covers titles and descriptions in several languages, the role of each column (`role`, #68), metrics, licenses, sources and coverage. `fdl commit` reads and checks them, including that the columns they name exist; `fdl check` does the same without committing (#29).

A token-authenticated S3 gateway can use one dataset URL for both reads and writes (#104).

The CLI stores only hosts and the external DuckLake input in `.fdl/config.json`. Keep credentials separate. Use `id` for package identity. Catalog listing policies and build tool settings belong to the consuming tools (#90).

When a build needs a specific vocabulary release, pin the package in `dependencies` like any other input. A column can use `rdfType` without a package dependency. An optional `rdfType` gives the absolute URI of the [RDF class](https://datapackage.org/standard/table-schema/#rdftype) that the values identify. FDL checks URI syntax and preserves the value without fetching it. Check keys, code formats and dates before joining columns that share a class.

## Commit manifest

The CLI writes an FDL descriptor at `datapackage-<ID>.json` with an FDL `$schema`.

- Each table is one resource. A package can also publish named files from `resources` with locked dependencies and no tables (#87).
- Iceberg tracks table files both locally and on the host (#74).
- Iceberg stores field IDs, the last assigned ID, exact types and nested fields. Readers use the fixed REST catalog to recover the physical schema. The manifest retains logical field names, general types, descriptions and keys. A table-free package needs no Iceberg lookup.
- It does not contain the URL of the host. Upstreams are recorded with their URLs in `dependencies` (#60)

Profiles are optional. Use `fdl commit --profile` or `fdl publish --profile -m "Update"` when creating a new commit to include column statistics and sample rows. Check the samples before publication. You cannot add profiles to a frozen commit.

For DuckLake inputs, read the current files from its catalog at build time. Once committed, resolve files from the Iceberg snapshot. Python writers can prepare and freeze a SQLite working catalog with `fdl.build` (#78).

## Layout on a host

```text
datapackage.json                 version list
datapackage-<ID>.json            commit manifest (the same bytes on every host)
commits/ID                       permanent name and ID (#92)
commits/<ID>/recovery.json       writer recovery record
commits/<ID>.db                  copy of the DuckLake catalog, for the next build (#57)
releases/<version>.json          record of each publication, to make the list again (#62)
catalog/<ID>/…                   Iceberg metadata written with this host's URL
rest/<ID>/v1/…                  static Iceberg REST catalog
tables/…                         data files and delete files shared across commits
profiles/<hash>.json             per-table profiles shared across commits
assets/…                         named files, documents and files referenced by rows (#59, #64, #87)
```

Resolve `latest` once with `fdl url` or the version list. Connect to `<url>/rest/<commit>` for all tables in that release. Each package with tables has one fixed Iceberg REST catalog per commit. Packages without tables have none.

Use `rest/<commit>` to read a table. Iceberg metadata contains host-specific absolute URLs.

## Versions

Use `name` alone for SemVer. `fdl log` prints version, commit ID and publication time. Expiration is public as `fdl:expired`. A surviving expired manifest indicates unfinished cleanup to the writer. This decision supersedes the older layout, publication order and compatibility rules.

Upgrade readers to support both kinds of index entries first. To retain the URL and dataset ID, stop legacy writers and use `fdl host migrate` to append the next major release (#100).

For new releases the writer conditionally creates `releases/<version>.json` before updating the index. It contains the release entry and, after the first release, `previous` with the preceding version number. Writers check this chain without listing objects. Expiration first records a UTC timestamp in `releases/<version>.expired.json`, then updates the index. Keep these immutable records. `fdl host repair` verifies them against the identity reservation and active manifests and rebuilds the index. It never creates records from index entries.

| Property | Content |
| --- | --- |
| `path` | Relative path to the commit manifest |
| `hash` | SHA-256 of the commit manifest's bytes |
| `name` | SemVer |
| `fdl:published` | When the version was published |
| `fdl:commit` | UUIDv7 |
| `fdl:expired` | When the data of an old version was deleted (optional) |

`fdl publish` chooses the number from the difference to the previously published version (#15, #54):

- major — Remove or rename a table or column, change a column type, change or remove a primary key, or remove a unique or foreign key
- minor — Add a table, column or key, add or remove a document, or replace an upstream dataset
- patch — Update rows, edit a title or description, revise an existing document, or update the version of the same upstream dataset

Authors can only raise the level. Users choose an exact version (`@1.4.27`), a compatible range (`@^1`) or the latest (`@latest`). In a URL served by a gateway, the version is a path segment (`/@1.4.27/`, #91).

## Federation

Use `fdl install`, `fdl uninstall` and `fdl list` for dependencies. Use `fdl add` and `fdl remove` for local tables (#98). Adding a dependency without a version records ^V and locks the resolved version V.

Use Queria by default. An explicit registry or FDL_REGISTRY replaces it completely. Resolve names under the selected base at `owner/dataset/`. Use `owner/dataset@range` for the default registry and an explicit URL and range for other hosts. Lock format 2 stores the declaration, URL, dataset ID, version, commit and manifest hash for each dependency. Publication sends no ping. See the [dependency specification](../docs/spec/dependencies.md).

## Commands

| Command | Role |
| --- | --- |
| `fdl init` | Create datapackage.json, README.md and .gitignore |
| `fdl add FILE` | Import a single file as a table |
| `fdl remove TABLE` | Remove a working table |
| `fdl install SOURCE [--name NAME]` | Declare and pin a dependency. A URL requires a name |
| `fdl uninstall NAME` | Remove a dependency declaration and its pin |
| `fdl update [NAME...]` | Refresh pins within the declared version ranges |
| `fdl check` | Check files, descriptions and dependency pins offline |
| `fdl install` | Resolve inputs for the build |
| `fdl sql FILE` | Run the file or standard input (`-`) in one transaction with locked inputs and the working catalog (#96). |
| `fdl duckdb [-- ARGS...]` | Open the DuckDB CLI with the same inputs and working catalog. |
| `fdl run -- COMMAND [ARGS...]` | Run a command with DuckLake paths and locked inputs in its environment |
| `fdl install --frozen` | Verify an existing lock against declarations and hosts without changes (#88) |
| `fdl commit` | Freeze the content and write the commit manifest |
| `fdl diff` | Show the difference between two commits |
| `fdl log` | List the published versions |
| `fdl mirror` | Save one release for offline Iceberg queries (#79) |
| `fdl url` | Print version, commit, fixed manifest URL and, for tables, a fixed catalog URL as JSON |
| `fdl push` | Upload a commit to a host |
| `fdl publish` | Number and publish a pushed commit |
| `fdl restore` | Make a commit with the content of an earlier version. Publishing it gives it a new number |
| `fdl ducklake fetch` | Get the DuckLake catalog of a published version |
| `fdl host migrate` | Verify legacy history and, with `--yes`, publish the first modern major at the same URL |
| `fdl host repair` | Make the version list again from the records |
| `fdl host expire` | Delete the data of old versions |
| `fdl host unlock` | Inspect an S3 writer lock or release it after confirming the writer has stopped (#75) |

## Open questions

See the [open questions in the design decisions](decisions.md#open-questions).

## Offer an optional pinned DuckLake catalog (#105)

On the first push or publish, `--ducklake` builds `catalog/<commit>/metadata.db` before the public descriptor. Reader catalogs use DuckDB v1.5.0 storage and DuckLake 1.0. With the default extension, readers need DuckDB 1.5.2 or later.
