# FDL

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

FDL is a data package manager. Install a published dataset, query it with SQL and share your own tables and files as a versioned package. [Try the quick start](docs/introduction/quick-start.md).

FDL is a static-file layout and a CLI for publishing and consuming datasets from any static host: S3, Cloudflare R2, GitHub Pages, or a local folder. Readers query datasets directly over HTTP without running a database server — using Apache Iceberg readers such as DuckDB or a JavaScript library.

```
<host>/
  datapackage.json                  version list (FDL)
  datapackage-<commit>.json         commit manifest (table descriptions and constraints)
  commits/ID                        destination name and ID reservation
  commits/<commit>/recovery.json    required writer recovery record
  releases/<version>.json           durable release record
  catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json
                                    Apache Iceberg v3 metadata
  rest/<commit>/v1/                 static Iceberg REST catalog endpoints
  tables/…                          Parquet data files (shared across versions)
  assets/<sha256>                   named files, guides and row-referenced files
  profiles/<sha256>.json            optional table profiles (--profile)
```

For a source checkout, see [the development setup](CONTRIBUTING.md#getting-started). The initial build requires Rust. Python edits use the installed extension.

The full documentation and FDL specification are at [fdl.queria.io](https://fdl.queria.io).

- [Static Database architecture](https://fdl.queria.io/spec/architecture)
- [Getting started](https://fdl.queria.io/introduction/quick-start) & [Publishing guide](https://fdl.queria.io/publishing/hosts)
- [Metadata and catalog authoring](https://fdl.queria.io/creating/metadata) & [Private hosts and authentication](https://fdl.queria.io/publishing/authentication)
- [Reading (DuckDB, JS/browser)](https://fdl.queria.io/using/sql) & [Dependencies (`fdl-lock.json`)](https://fdl.queria.io/using/install)

Packages can publish named files and locked dependencies without any local tables.
For example, add `{"name":"financials","path":"semantic/financials.ossie.yml"}`
to the `resources` array in `datapackage.json`. FDL snapshots the bytes at commit
time. Keep the name when moving the file. Readers use the published path, and
`fdl restore` recovers the original relative path from the writer record.

Use `fdl url` to resolve a release once. Packages without tables require no Iceberg REST endpoints. Readers use FDL descriptors based on Data Package properties. A table has no `path` or `data`, so the descriptor does not claim full Data Package compliance.

Publication records under `releases/` are immutable. The writer records the number before updating the public index. `fdl host repair` verifies these records and reconstructs the index. To keep the same public URL, verify the existing history and publish the next major release with [fdl host migrate](docs/reference/cli.md).

## Key concepts

- **Zero-server Static Database**: Every published version is immutable static files (Parquet + Iceberg v3 + static REST endpoints + FDL metadata). Readers only need HTTP `GET` and `Range` requests — with DuckDB, or another Iceberg reader in a browser.
- **Package manager workflow**: Declare upstream dataset dependencies with SemVer ranges in `datapackage.json`, pin exact versions and hashes in `fdl-lock.json` (`fdl install`, `fdl uninstall`, `fdl list`, `fdl update`), and read the validated lock offline (`fdl list --json`).
- **Self-describing metadata catalog**: Table and column descriptions, multilingual translations, licenses, column class URIs, and Markdown guides live alongside your data and export as JSON (`fdl export`).
- **Automatic SemVer**: `fdl publish` diffs each commit against the latest version — patch for data updates or text edits, minor for new tables, columns or keys, major for removed keys or breaking schema changes. Use `fdl publish --major` when a change alters the meaning of existing values.
- **Public or private hosts**: Serve open data publicly or place private datasets behind an HTTP authentication proxy (Cloudflare Access, OAuth 2.0 / OIDC, API keys) using `credentials.toml` or `FDL_DEP_<NAME>_TOKEN` without embedding secrets in manifests.

## Read an existing package

FDL resolves package names on Queria by default. To use your own static host, set `FDL_REGISTRY` to the directory above the owner and dataset names.

```sh
fdl log --from queria/calendar
fdl url --from queria/calendar 1.2.1
```

In a project, run `fdl install queria/calendar@^1.0.0` to lock the release. Each declaration stores the resolved URL and version range, including when using the default registry. The version 2 lock pins each resolved URL, dataset ID, version, commit and manifest hash alongside the original request. You can use `--registry` for a different host on each addition or pass a URL directly with `fdl install URL --name calendar`. See [registry resolution](docs/spec/registry.md).

## Quick start

The examples below use a development revision. Install `fdl` with [uv](https://docs.astral.sh/uv/) or pipx. It needs Python 3.11 or later:

Pin `fdl-cli==0.50.2` if you use the commands of FDL 0.50.x.

```sh
FDL_REF=e023d73dcfd4af60da53460fc1663fe5a3679fb8
uv tool install "git+https://github.com/queria-io/fdl.git@$FDL_REF"
fdl --version
```

Create a dataset, add a table, and publish to a local folder:

```sh
mkdir shop && cd shop
fdl init
fdl add ../sales.csv
fdl host add
export FDL_AUTHOR_NAME=Alice
fdl publish -m "First sales"
```

In the development branch, `fdl add` edits DuckLake in `.fdl/metadata.db`
and keeps data under `tables/`. Commit freezes local Iceberg metadata. Use
`fdl publish --minor` for a first release at 0.1.0. Automatic updates then
stay in 0.x until you publish a new commit with `--major`.

Run `fdl url` to print the fixed manifest and catalog URLs as JSON. Serve the folder at the configured URL with HTTP Range support.

## Run a build

Run `fdl sql build.sql` to write tables to the working DuckLake catalog `lake`.
FDL verifies pinned inputs with their hosts and attaches each public HTTP(S)
Iceberg catalog under its dependency alias. For example, after adding `shop`,
use `SELECT * FROM shop.main.sales`. Open `fdl duckdb` for an interactive
session with a matching DuckDB CLI on PATH.

In Python, `with fdl.connect() as db:` gives you the same catalogs.
Use `fdl.attach_inputs(db)` to add just the inputs to an existing connection.
See the examples for [SQL](docs/using/sql.md), [Python](docs/using/python.md), [JavaScript](docs/using/javascript.md) and [dbt](docs/creating/ducklake.md).

`fdl run` passes the DuckLake catalog (`FDL_WORKING`), data directory
(`FDL_DATA_PATH`) and locked inputs to a command in the project directory.
For a dependency named `shop`, read `FDL_DEP_SHOP` for the fixed
Iceberg REST catalog URL.

```sh
fdl run -- python build.py
fdl run -- dbt build
```

Use your own script or dbt profile to read the variables. Projects without
dependencies can run directly without a lockfile.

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

Run `fdl config show` to inspect destinations and external DuckLake settings in `.fdl/config.json`.

## Commands

| Command | What it does |
| --- | --- |
| `fdl init [--name NAME]` | Initialize `datapackage.json`, `README.md`, and `.gitignore` |
| `fdl add FILE [--replace] [--name [SCHEMA.]TABLE] [--type COL=TYPE]...` | Import CSV, JSON, or Parquet as a table with field IDs and column statistics |
| `fdl remove TABLE` | Remove a table from the next commit |
| `fdl check` | Check local files, descriptions and dependency pins offline |
| `fdl status [--to HOST]` | Show current commit, host state, and uncommitted changes |
| `fdl host add\|list\|remove` | Configure local folder or `s3://` publish hosts |
| `fdl commit [--profile] [--data-only \| --meta-only] [--to HOST] [-m MSG]` | Freeze tables and descriptions into an immutable commit |
| `fdl push [--to HOST] [COMMIT]` | Upload files, Iceberg v3 metadata, and commit manifest to a host |
| `fdl publish [--profile] [--to HOST] [-m MSG] [--minor \| --major] [COMMIT]` | Commit changes if needed, push to the host, assign the next SemVer version, and update `datapackage.json` |
| `fdl ducklake fetch [--to HOST] [--pushed \| VERSION]` | Fetch a published DuckLake catalog to continue incremental builds |
| `fdl export [--from URL \| --to HOST] [VERSION] [-o FILE \| --out-dir DIR]` | Export normalized FDL metadata (with `--meta-only` for data-less catalogs) |
| `fdl install SOURCE [--name NAME]` | Declare and pin a package by name or URL. A URL requires an alias. |
| `fdl uninstall NAME` | Remove a dependency |
| `fdl sql FILE` | Run SQL with locked inputs and the working catalog. Use `-` for standard input. |
| `fdl duckdb [-- ARGS...]` | Open the DuckDB CLI with the same inputs and working catalog. |
| `fdl run -- COMMAND [ARGS...]` | Run a command with DuckLake paths and locked inputs in its environment |
| `fdl list --json` | Check local pins against declarations and print the lock |
| `fdl install [--frozen]` | Resolve missing and changed pins. Use `--frozen` to verify existing pins online without writing. |
| `fdl update [NAME...]` | Update locked dependency versions within their declared SemVer ranges |
| `fdl log [--to HOST \| --from URL]` | List published versions |
| `fdl url [--to HOST \| --from URL] [VERSION]` | Print fixed manifest and optional catalog URLs as JSON |
| `fdl diff [--to HOST \| --from URL] OLD NEW` | Compare two versions or commits |
| `fdl restore [--to HOST] [--data-only] VERSION -m REASON` | Create a local commit from a published version |
| `fdl host expire [--to HOST] VERSION... [--yes] [--resume]` | Delete data, Iceberg metadata, and commit manifests of retired versions |
| `fdl host unlock [--stopped-owner UUID]` | Inspect a writer lock or explicitly release a stopped writer’s lock |
| `fdl host repair [--to HOST]` | Rebuild `datapackage.json` from `releases/` records |

On S3-compatible storage, `fdl push` and `fdl publish` require read and write permissions on the dataset prefix (and list permission on Amazon S3, which answers 403 instead of 404 for a missing file without it); `fdl host repair` also requires list permission, and `fdl host expire` list and delete permission.

## Earlier releases

FDL 0.50.x (DuckLake metadata snapshots) is preserved under the [`v0.50.2`](https://github.com/queria-io/fdl/releases/tag/v0.50.2) release. See [Moving from FDL 0.50.x](https://fdl.queria.io/publishing/migrating-from-v1) to publish an existing 0.50.x dataset in the current layout.

## License

MIT
