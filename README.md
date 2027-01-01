# FDL

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Publish versioned datasets as static files — FDL manifests using [Data Package](https://datapackage.org/) properties paired with [Apache Iceberg](https://iceberg.apache.org/) v3 metadata and Parquet data files.

FDL is a static-file layout and a CLI for publishing and consuming datasets from any static host: S3, Cloudflare R2, GitHub Pages, or a local folder. Readers query datasets directly over HTTP without running a database server — using Apache Iceberg readers such as DuckDB or a JavaScript library.

```
<host>/
  datapackage.json                  version list (Data Package 2.0 Data Catalog)
  datapackage-<commit>.json         commit manifest (table descriptions and constraints)
  releases/<version>.json           durable release record
  catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json
                                    Apache Iceberg v3 metadata
  rest/                             static Iceberg REST catalog endpoints
  tables/…                          Parquet data files (shared across versions)
  assets/<sha256>                   named files, guides and row-referenced files
  profiles/<sha256>.json            table summary profiles
```

The full documentation and FDL specification are at [fdl.queria.io](https://fdl.queria.io).

- [Static Database architecture](https://fdl.queria.io/concepts/architecture)
- [Getting started](https://fdl.queria.io/getting-started) & [Publishing guide](https://fdl.queria.io/guides/publishing)
- [Metadata and catalog authoring](https://fdl.queria.io/guides/metadata) & [Private hosts and authentication](https://fdl.queria.io/guides/authentication)
- [Reading (DuckDB, JS/browser)](https://fdl.queria.io/guides/reading) & [Dependencies (`fdl-lock.json`)](https://fdl.queria.io/guides/upstreams)

Packages can publish named files and locked dependencies without any local tables.
For example, add `{"name":"financials","path":"semantic/financials.ossie.yml"}`
to the `resources` array in `datapackage.json`. FDL snapshots the bytes at commit
time. Keep the name when moving the file. Readers use the published path, and
`fdl restore` uses the original relative path.

## Key concepts

- **Zero-server Static Database**: Every published version is immutable static files (Parquet + Iceberg v3 + static REST endpoints + FDL metadata). Readers only need HTTP `GET` and `Range` requests — with DuckDB, or another Iceberg reader in a browser.
- **Package manager workflow**: Declare upstream dataset dependencies with SemVer ranges in `datapackage.json`, pin exact versions and hashes in `fdl-lock.json` (`fdl add`, `fdl remove`, `fdl list`, `fdl lock`, `fdl update`), and inject endpoints into build commands (`fdl env`, `fdl run`).
- **Self-describing metadata catalog**: Table and column descriptions, multilingual translations, licenses, column class URIs, metrics, and Markdown guides live alongside your data and export as JSON (`fdl export`).
- **Automatic SemVer**: `fdl publish` diffs each commit against the latest version — patch for data updates or text edits, minor for new tables, columns or keys, major for removed keys or breaking schema changes. Use `fdl publish --major` when a change alters the meaning of existing values.
- **Public or private hosts**: Serve open data publicly or place private datasets behind an HTTP authentication proxy (Cloudflare Access, OAuth 2.0 / OIDC, API keys) using `credentials.toml` or `FDL_DEP_<NAME>_TOKEN` without embedding secrets in manifests.

## Read an existing package

FDL resolves package names on Queria by default. To use your own static host, set `FDL_REGISTRY` to the directory above the owner and dataset names.

```sh
fdl log --from queria/calendar
fdl url --from queria/calendar 1.2.1 --sql
```

In a project, run `fdl add queria/calendar@^1.0.0` to lock the release. The declaration stores `queria/calendar@^1.0.0`. Direct URLs and custom registries store a URL and version instead. The version 2 lock pins each resolved URL, dataset ID, version, commit and manifest hash alongside the original request. You can use `--registry` for a different host on each addition or pass a URL directly with `fdl add calendar URL`. See [registry resolution](docs/spec/dependencies.md#static-registry-resolution).

## Quick start

Install `fdl` with [uv](https://docs.astral.sh/uv/) or pipx. It needs Python 3.11 or later:

Pin `fdl-cli==0.50.2` if you use the commands of FDL 0.50.x.

```sh
uv tool install 'fdl-cli==0.55.0'
fdl --version
```

Create a dataset, add a table, and publish to a local folder:

```sh
mkdir shop && cd shop
fdl init
fdl table add ../sales.csv
fdl host add
export FDL_AUTHOR_NAME=Alice
fdl publish -m "First sales"
```

In the development branch, `table add` edits DuckLake in `.fdl/metadata.db`
and keeps data under `tables/`. Commit freezes local Iceberg metadata. Use
`fdl publish --minor` for a first release at 0.1.0. Automatic updates then
stay in 0.x until you publish a new commit with `--major`.

Serve the folder locally and query it with DuckDB:

```sh
fdl serve
# In another terminal:
fdl url --sql
```

## Incremental builds from Python

Use `fdl.build` when multiple writers need a SQLite DuckLake catalog. Start in a fresh
directory for each run. For an update, fetch the previous DuckDB catalog with
`fdl ducklake fetch` and pass its path as `source`. Pass `None` on the first run.

```python
from pathlib import Path
from fdl import build

work, data = Path("work.sqlite"), Path("tables")
host = "https://example.org/shop/tables/"
previous = Path("metadata.db")
build.start(work, data=data, published=host,
            source=previous if previous.is_file() else None)
# Attach work with META_TYPE 'sqlite', DATA_PATH set to the absolute data
# directory and DATA_INLINING_ROW_LIMIT 0. Close the writers before freezing.
files = build.freeze(work, previous, published=host)
```

The host prefix must end in `/`. Use a trusted catalog. New data and delete files
stay local. Existing ones are read from the host. To detect rebuilds with identical
rows, call `build.same_contents(work, snapshot_id, data=data)` before freezing.
Pass trusted connection statements in `setup` for private files. The comparison
may read changed tables in full. Freeze returns live paths relative to `tables/`
by table name. For tables with both old and new files, stage the new files on
the host before committing. Run `fdl config ducklake metadata.db --path tables/`, then use the usual commit, push and publish commands.

## Local settings

Use `fdl host add` to select a destination and `fdl config dbt target/manifest.json`
to read dbt metadata. Add `--sql` to publish compiled SQL. Inspect these settings
with `fdl config show`. The CLI keeps them in the ignored `.fdl/config.json`.
Run `fdl config migrate` once for a checkout with settings in `datapackage.json`.
Migration keeps the dataset UUID under `id`. For projects that hide undescribed
tables, run `fdl config listing --hide-undescribed` in each fresh checkout and
CI job. Hidden tables remain queryable. Use `hidden: true` in a schema or
table description for a rule shared through Git.

## Commands

| Command | What it does |
| --- | --- |
| `fdl init [--name NAME]` | Initialize `datapackage.json`, `README.md`, and `.gitignore` |
| `fdl table add FILE [--name [SCHEMA.]TABLE] [--type COL=TYPE]...` | Import CSV, JSON, or Parquet as a table with field IDs and column statistics |
| `fdl table remove TABLE` | Remove a table from the next commit |
| `fdl check` | Validate descriptions and list documents, tables, columns, guides, and keys |
| `fdl status [--to HOST]` | Show current commit, host state, and uncommitted changes |
| `fdl host add\|list` | Configure local folder or `s3://` publish hosts |
| `fdl commit [--data-only \| --meta-only] [--to HOST] [-m MSG]` | Freeze tables and descriptions into an immutable commit |
| `fdl push [--to HOST] [COMMIT]` | Upload files, Iceberg v3 metadata, and commit manifest to a host |
| `fdl publish [--to HOST] [-m MSG] [--data-only \| --meta-only] [--minor \| --major] [COMMIT]` | Commit changes if needed, push to the host, assign the next SemVer version, and update `datapackage.json` |
| `fdl serve [--to HOST]` | Serve a local host folder over HTTP with CORS and Range support |
| `fdl ducklake fetch [--to HOST] [--pushed \| VERSION]` | Fetch a published DuckLake catalog to continue incremental builds |
| `fdl export [--from URL \| --to HOST] [VERSION] [-o FILE \| --out-dir DIR]` | Export normalized FDL metadata (with `--meta-only` for data-less catalogs) |
| `fdl add\|remove\|list` | Manage upstream dataset dependencies and SemVer ranges |
| `fdl lock [--verify]` | Resolve and verify `fdl-lock.json` |
| `fdl update [NAME...]` | Update locked dependency versions within their declared SemVer ranges |
| `fdl env` | Print `FDL_DEP_<NAME>*` environment variables from `fdl-lock.json` |
| `fdl run -- COMMAND [ARGS...]` | Run a build command with locked dependency variables injected |
| `fdl log [--to HOST \| --from URL]` | List published versions |
| `fdl url [--to HOST \| --from URL] [--sql] [VERSION]` | Print reader URL or DuckDB `ATTACH` SQL |
| `fdl diff [--to HOST \| --from URL] OLD NEW` | Compare two versions or commits |
| `fdl restore [--to HOST] [--data-only] VERSION -m REASON` | Republish an earlier version under a new version number |
| `fdl expire [--to HOST] VERSION... [--yes] [--resume]` | Delete data, Iceberg metadata, and commit manifests of retired versions |
| `fdl repair [--to HOST]` | Rebuild `datapackage.json` from `releases/` records |

On S3-compatible storage, `fdl push` and `fdl publish` require read and write permissions on the dataset prefix (and list permission on Amazon S3, which answers 403 instead of 404 for a missing file without it); `fdl repair` also requires list permission, and `fdl expire` list and delete permission.

## Earlier releases

FDL 0.50.x (DuckLake metadata snapshots) is preserved under the [`v0.50.2`](https://github.com/queria-io/fdl/releases/tag/v0.50.2) release. See [Moving from FDL 0.50.x](https://fdl.queria.io/guides/migrating-from-v1) to publish an existing 0.50.x dataset in the current layout.

## License

MIT
