# FDL v2 design

[日本語](overview.ja.md) · [Design decisions](decisions.md)

FDL v2 is a CLI for distributing datasets from any place that serves static files. A distribution can be read with HTTP GET and Range requests alone, and standard Apache Iceberg readers can query it with SQL. This page summarizes only what the [design decisions](decisions.md) have settled. Numbers in parentheses refer to those decisions.

Use DuckLake to create and update data. The FDL CLI packages tables and descriptions, freezes their contents with `fdl commit`, uploads them with `fdl push`, and publishes a version with `fdl publish`. FDL JS is read-only. It cannot insert, update or delete rows, change schemas, create commits or publish versions.

## Goals

1. Distribute datasets as Apache Iceberg tables so that the many tools that read Iceberg can read them
2. Replace FDL-specific formats (tables.json, version.json, metadata.db) with standards: Iceberg v3 for tables and Data Package 2.0 for manifests, used the way npm uses package.json
3. Keep FDL simple: no data production, no branches or merge, no notifications
4. Follow a packaging lifecycle like npm: commit, push and publish, semver versions, and users choosing a fixed version, a compatible range or the latest. Users can record the versions they use in a lock file
5. Let anyone distribute from any place that serves static files, starting with Queria's datasets
6. Give FDL JS and other Iceberg clients the same static REST catalog. A fixed catalog URL is enough to read tables without the Data Package manifest (#41a)

## Standards and tools

| Adopted | Used for |
| --- | --- |
| Apache Iceberg v3 (with Puffin deletion vectors) | Tables that readers query |
| Data Package 2.0 | Commit manifests (`datapackage-<ID>.json`) |
| Data Package data catalog (`profile: data-package-catalog`) | Version lists and registry listings |
| Parquet | Data files |
| Semantic Versioning | Version numbers and ranges |
| SHA-256 (`sha256:` prefix) | `hash` of files and manifests |
| UUIDv7 | Commit IDs |
| HTTP GET, Range and ETag | Reading from hosts and detecting updates |
| Rust, the iceberg crate, DuckDB 2.x | Implementation (#22) |
| DuckDB and Icebird | Reference readers used for verification |

Not adopted: DCAT 3 and CKAN compatibility, ResourceSync, DuckLake as a distribution format (it is read as input, and a copy is kept for the next build, #18, #57), and a running Iceberg REST Catalog server (its responses are static files).

## Overview

![Sources and data become a commit, which is pushed to a host and listed in the version list by publish. A registry reads the version list](lifecycle.png)

1. Update: data is produced with `fdl add` or an external tool such as dbt with DuckLake. FDL does not produce data (#3). Large data can be written to the host directly (#16)
2. `fdl commit`: freezes the content locally. It reads and checks the descriptions, checks the primary keys against the data, reads the per-table file lists, computes profiles and writes a datapackage.json that refers to its parent commit (#12, #14, #18, #63)
3. `fdl push`: uploads the commit to a host and generates Iceberg metadata with that host's URL. A pushed commit can be read only by its ID (#2, #14)
4. `fdl publish <commit>`: gives a pushed commit a semver number and adds it to the version list. Data is not uploaded again (#14, #15)

A commit is checked before publishing by reading it by ID. Approval is a feature of the host or the registry, not of FDL (#18). For daily automatic updates, CI runs commit, push and publish in sequence.

## History

History is a single line of commits that follow their parents. To fix an older version, a commit can take an older commit as its parent. FDL has no named branches, merge, clone or pull (#13). A commit represents the whole content at that point, so an older commit can be published while newer ones stay unpublished.

Like a Git commit, a commit records its time, author and message. It also keeps the HEAD of the source repository in `fdl:gitHead` (#43).

## Sources

The whole dataset is described in the source datapackage.json (#30). Each table is described in `<table>.fdl.yml`, or in `<table>.fdl.md` whose front matter has the same keys and whose body is the table's guide. The vocabulary covers titles and descriptions in several languages, column semantics (`entity`, `dimension`, `granularity`), metrics, licenses, sources and coverage. `fdl commit` reads and checks them, including that the columns they name exist; `fdl check` and `fdl preview` do the same without committing (#29).

Hosts are named in the source datapackage.json under `fdl:publish`, and credentials come from environment variables. `fdl commit` removes this property, so a commit manifest does not say where it is hosted (#17).

A dataset built from others lists these upstreams in `fdl:upstreams`. `fdl pin` fixes the version of each before the build (#60).

## Commit manifest

A commit is described by `datapackage-<ID>.json` in the form of Data Package 2.0, with FDL's profile as `$schema` (#5, #25):

- Each table is one resource
- `fdl:files` lists the relative paths of its Parquet files with their sizes, row counts and SHA-256 hashes (#56), and `schema` describes its columns. Resources have no `path`
- Column IDs, delete files and the parent commit go in extension properties prefixed with `fdl:`
- It does not contain the URL of the host. Upstreams are recorded with their URLs in `fdl:upstreams` (#60)

Descriptions are only in the manifest, and SQL reads them with `read_json`. Table and column descriptions are also written to the standard fields of the Iceberg metadata (#51). Profiles, which hold column statistics and sample rows, are separate JSON files, one per table, referred to by `fdl:profile` of the resource (#44).

Files that already exist on the host are referenced, not uploaded. `fdl commit` reads only their size, Parquet footer and ETag with Range requests. Files on a different host cannot be referenced (#16). For datasets built with DuckLake, FDL reads the current file lists from the DuckLake catalog (#18).

## Layout on a host

```text
datapackage.json                 version list
datapackage-<ID>.json            commit manifest (the same bytes on every host)
commits/<ID>.db                  copy of the DuckLake catalog, for the next build (#57)
releases/<version>.json          record of each publication, to make the list again (#62)
catalog/<ID>/…                   Iceberg metadata written with this host's URL
rest/v1/…, rest/<ID>/v1/…       static Iceberg REST catalog
tables/…                         data files and delete files shared across commits
profiles/<hash>.json             per-table profiles shared across commits
assets/…                         shared documents and files that tables name, one resource per file (#59, #64)
```

Paths in a manifest are relative to the dataset root. Push writes data files, then `catalog/<ID>/` and `rest/<ID>/`, then `datapackage-<ID>.json`, so an interrupted push does not break what can already be read (#10, #42). The latest entry point `rest/v1/config` sends clients to the latest commit's catalog with `overrides.prefix` (#41, #65). DuckLake delete files are converted to Puffin deletion vectors without rewriting the original Parquet files (#10).

Iceberg v3 metadata contains absolute URLs, so `catalog/` is generated for each host. The version list records the metadata directory in `fdl:catalog`. To read tables from a published version, FDL JS uses the entry's `fdl:commit` to connect to `rest/<ID>` and uses Icebird to read the Iceberg manifests (#41a).

## Versions

The datapackage.json at the root is the version list. It uses the Data Package data catalog format (`profile: data-package-catalog`), and each resource is one published version (#19).

| Property | Content |
| --- | --- |
| `path` | Relative path to the commit manifest |
| `fdl:catalog` | Directory of the version's Iceberg metadata |
| `hash` | SHA-256 of the commit manifest's bytes |
| `fdl:version` | Semver number. Versions have no other names (#61) |
| `fdl:published` | When the version was published |
| `created`, `fdl:author`, `fdl:message` | Time, author and message copied from the commit manifest |
| `fdl:restored` | Commit whose content this version brought back (optional, #52) |
| `fdl:withdrawn` | Marks a version whose files were deleted because they must not be public (optional) |
| `fdl:expired` | When the data of an old version was deleted (optional) |

`fdl publish` chooses the number from the difference to the previously published version (#15, #54):

- patch when only rows or the versions of upstreams change
- minor when tables or columns are added, or descriptions or upstreams change
- major when tables or columns are removed or their types change

Authors can only raise the level. Users choose an exact version (`@1.4.27`), a compatible range (`@^1`) or the latest (`@latest`).

## Federation

A registry lists datasets by the URL of their version list and does not copy data. The registry and the catalog are the same thing, and every listed dataset must be readable as a static database (#20).

- Update detection: readers fetch the version list with ETag and compare `hash`. FDL has no notification feature
- Ping (optional): a registry may accept `POST <registry>/ping` with the URL of a version list. It accepts only registered URLs and reads them again itself. When `registries` is set in `fdl:publish`, `fdl publish` sends a ping. A failed ping does not fail the publish
- Harvesting: only between FDL-compatible registries
- Identifiers: `handle/dataset@version` goes through a registry. Identifiers starting with `./`, `../`, `/` or a URL scheme are read as paths

## Commands

| Command | Role |
| --- | --- |
| `fdl init` | Create datapackage.json, README.md and .gitignore |
| `fdl add` | Import a single file as a table |
| `fdl check` | Read and check descriptions without committing |
| `fdl preview` | Show tables and descriptions before committing |
| `fdl pin` | Look up the latest versions of upstream datasets before a build |
| `fdl commit` | Freeze the content and write the commit manifest |
| `fdl diff` | Show the difference between two commits |
| `fdl log` | List the published versions |
| `fdl url` | Show where to read a version, or the SQL that reads it with DuckDB |
| `fdl push` | Upload a commit to a host |
| `fdl publish` | Number and publish a pushed commit |
| `fdl restore` | Make a commit with the content of an earlier version. Publishing it gives it a new number |
| `fdl fetch` | Get the DuckLake catalog of a published version |
| `fdl repair` | Make the version list again from the records |
| `fdl expire` | Delete the data of old versions |
| `fdl withdraw` | Delete the files of versions that hold data that must not be published |

The names are provisional and will be settled after the commands for dataset users, such as install and update, are decided (#11).

## Open questions

See the [open questions in the design decisions](decisions.md#open-questions).
