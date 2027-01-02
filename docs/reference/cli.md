---
title: Commands
description: FDL commands, arguments, exit codes and changes to project files.
---

Run commands in the directory with the source `datapackage.json`. To run a command from elsewhere, such as in a script, put `-C DIR` or `--dir DIR` before the command, as with `git -C`. Use `-h` or `--help` to display help. Use `fdl -V` or `fdl --version` to print the CLI version.

Run `fdl add --help` for local imports or `fdl install --help` for package dependencies.

Use `--to HOST` to select a host in `.fdl/config.json`. FDL uses the only host or the one named `default` if you omit it. With `--from URL`, `fdl log`, `fdl url`, `fdl diff`, and `fdl export` read a dataset over HTTP without a local project. Private hosts are authenticated via `FDL_TOKEN` or `~/.config/fdl/credentials.toml` (see [Credentials](/spec/credentials)).

Run `fdl install queria/calendar` to add a dependency from Queria, the default registry. Use `--registry` to select another [static registry](/spec/registry). Use `fdl add` to import a local table.

## Scripting

Spell long options in full. With `-C DIR`, input files, SQL files and export paths are relative to DIR.

Exit codes are 0 on success, 1 for runtime errors and 2 for argument syntax errors. After starting a child, `run` and `duckdb` propagate its exit status. Use JSON from `fdl list --json`, `fdl url` and `fdl export` for automation. Display messages and formatted SQL tables can change.

Avoid the aliases `lake`, `memory`, `temp` and `system` for DuckDB queries. For example, use `fdl install city/lake --name lakes`.

## Make a dataset

| Command | What it does |
| --- | --- |
| `fdl init [--name NAME]` | Creates `datapackage.json`, `README.md`, and `.gitignore` in the current folder. The dataset name defaults to the folder name in lowercase |
| `fdl add FILE [--replace] [--name [SCHEMA.]TABLE] [--type COLUMN=TYPE]... [--encoding ENCODING]` | Imports a CSV, JSON, or Parquet file as a qualified `<schema>.<table>` table. Supports nested `STRUCT`/`LIST`/`MAP` and `JSON` columns, assigns stable field IDs, and records Parquet footer statistics. `--encoding` takes the encoding of non-UTF-8 text such as `shift_jis` |
| `fdl add --files PATH [--as NAME] [--from TABLE --column COLUMN] [--replace]` | [Collect files](/creating/resources) and record names and locations in `fdl.resources` |
| `fdl remove --files NAME` | Remove one exact file name from the next commit |
| `fdl remove TABLE` | Takes a table out of the next commit. Published versions keep it |
| `fdl check` | Check files, descriptions and dependency pins offline |
| `fdl status [--to HOST]` | Shows the last commit, whether the host has it, and the changes that are not committed |
| `fdl export [--from URL \| --to HOST] [VERSION] [--meta-only] [-o FILE \| --out-dir DIR]` | Outputs a normalized FDL manifest to stdout or `-o FILE`, or writes a host-identical `datapackage.json` + `assets/<sha256>` bundle to `--out-dir DIR`. With `--meta-only`, exports descriptions without local data files |

## Publish

| Command | What it does |
| --- | --- |
| `fdl host` | Groups the commands for adding and listing hosts |
| `fdl host add [STORE] [--url URL] [--name NAME]` | Adds a place to publish the dataset to. `STORE` is the folder or `s3://` address where FDL writes files (default `site`). `URL` is where readers get them (default `http://localhost:8000/` for a folder). `NAME` is for `--to` when there are several hosts |
| `fdl host add --gateway OWNER/DATASET [--name NAME]` | Use the dataset URL for both reads and token-authenticated writes. Accepts a package name or a gateway URL. [Publishing](/publishing/hosts) |
| `fdl host list` | Lists the hosts with their URLs and stores |
| `fdl host remove NAME` | Removes the local entry. Published files stay in place |
| `fdl config show` | Prints settings for this checkout as JSON |
| `fdl config ducklake CATALOG [--path PREFIX]` | Uses an external DuckLake catalog. The data prefix on the host defaults to `tables/` |
| `fdl config unset ducklake` | Clears one setting without deleting the input files |
| `fdl publish [--ducklake] [--profile] [--to HOST] [-m MESSAGE \| --message MESSAGE]... [--minor \| --major] [COMMIT]` | Commits changes if needed, pushes to the host, assigns a SemVer version number, and makes it the latest. Prints `nothing to publish` if nothing changed |
| `fdl commit [--profile] [--data-only \| --meta-only] [--to HOST] [-m MESSAGE \| --message MESSAGE]...` | Freezes the dataset, or one part of it, into an immutable commit and prints its ID (for reviewing with `fdl diff` before publishing or publishing parts separately). Changes since the previous commit go to stderr |
| `fdl push [--ducklake] [--to HOST] [COMMIT]` | Copies a commit to a host and writes its Iceberg v3 metadata and static REST endpoints |
| `fdl ducklake` | Groups the commands for DuckLake catalogs |
| `fdl ducklake fetch [--to HOST] [--pushed \| VERSION]` | Fetches the DuckLake catalog of a published version, or of the last pushed commit if it builds on the latest version, to continue building on it |

Use `--profile` only when creating a new commit. It includes column statistics and sample rows. Publishing a frozen commit with this flag fails.

If a local commit is pending, `fdl publish` retries it only when the working contents match. Differences or inspection errors stop publication. Use `fdl publish COMMIT` to select the frozen contents or run `fdl commit` first to include edits. `-m` only describes a newly created commit. For a partial release with a pending commit, run `fdl commit --data-only` or `fdl commit --meta-only` first and publish the resulting ID. `COMMIT` cannot be combined with `-m`, `--data-only`, or `--meta-only`. `--data-only` keeps the descriptions of the latest version; `--meta-only` keeps its data. Use `publish --minor` for at least a minor increase or `--major` for a major increase. Use `publish --minor` on the first release to start at `0.1.0`. Breaking changes then increase the minor version until you publish a new commit with `--major` to reach `1.0.0`.

Use `fdl export` for the working description. A version requires `fdl export --to HOST VERSION` or `fdl export --from URL VERSION`. An unavailable version fails without writing output.

### Add a new format at the same URL

`fdl host migrate [--to HOST] --id UUID --index-sha256 HEX [--yes]` publishes local HEAD as the next major on a host containing only historical releases. Regular `publish` cannot start a migration.

The default is a read-only check. Add `--yes` to publish. See [preparation, examples and recovery](/publishing/migrating-release-history).

## Dependencies

See [Dependencies](/using/install) and [the dependency specification](/spec/dependencies).

| Command | What it does |
| --- | --- |
| `fdl install OWNER/DATASET[@REQ] [--name NAME] [--registry BASE]` | Resolve a name and lock the resulting URL dependency |
| `fdl install URL --name NAME [--version RANGE]` | Declares a dependency in `datapackage.json` and resolves it into `fdl-lock.json` |
| `fdl uninstall NAME` | Removes a dependency from `datapackage.json` and `fdl-lock.json` |
| `fdl list` | Lists declared dependencies with their ranges and locked versions |
| `fdl install` | Resolve new or changed declarations and keep the other locked versions. |
| `fdl install --frozen` | Check all declarations against the existing lock, then verify pinned releases and manifest hashes online without writing files. |
| `fdl update [NAME...]` | Updates all or named locked entries to the newest published version matching their declared SemVer range |
| `fdl sql FILE` | Run SQL with locked inputs and the working catalog. Use `-` for standard input. |
| `fdl duckdb [-- ARGS...]` | Open the DuckDB CLI with the same inputs and working catalog. |
| `fdl run -- COMMAND [ARGS...]` | Run a command with DuckLake paths and locked inputs in its environment |
| `fdl list --json` | Check pins offline and print the lock as JSON. |

## SQL and the interactive shell

`fdl sql build.sql` and `fdl sql -` run the entire file or standard input in one DuckDB transaction. If any statement fails, DuckDB rolls back changes to tables and rows in the working DuckLake. Files already written by `COPY` can remain on disk.

FDL rejects explicit transaction control statements such as `BEGIN`, `COMMIT` and `ROLLBACK` before executing any SQL. Use `fdl duckdb` or `fdl.connect()` to manage transactions yourself.

`fdl duckdb` uses the `duckdb` executable on PATH. Install the same DuckDB version as in FDL’s Python environment. This command lists attached databases when the session opens.

```sh
fdl duckdb -- -cmd "SHOW DATABASES"
```

Both commands verify locked dependencies and select the working DuckLake catalog `lake` by default. Both read [authenticated dependencies](/publishing/authentication) directly with the same settings as [Python](/using/python). Use trusted projects, SQL and startup arguments only. [SQL](/using/sql) · [dbt](/creating/ducklake)

## Build commands

`fdl -C DIR run -- COMMAND [ARGS...]` starts the command directly in DIR without a shell and returns its exit code. FDL checks declared dependencies against the local lock before launch. No lockfile is needed without dependencies.

[Environment variables](/reference/environment) · [Python API](/reference/python)

## Work with versions

| Command | What it does |
| --- | --- |
| `fdl log [--to HOST \| --from URL]` | Lists the published versions, newest first |
| `fdl mirror URL DIRECTORY [--version VERSION] [--interval-ms MS]` | [Mirror one release](/using/sql) for local queries. Prints JSON with the commit ID and the number of distinct data, delete, resource and profile files |
| `fdl url [VERSION] [--from SOURCE \| --to HOST]` | Print JSON with version, commit, manifest URL and a catalog URL for packages with tables. |
| `fdl diff [--to HOST \| --from URL] OLD NEW` | Shows what changed between two versions or commits |
| `fdl restore [--to HOST] [--data-only] VERSION (-m REASON \| --message REASON)...` | Commits the content of an earlier version again. With `--data-only`, keeps the latest descriptions |
| `fdl host expire [--to HOST] VERSION... [--yes] [--resume]` | Deletes the data, Iceberg metadata, profiles, unreferenced files, and commit manifests of retired versions |
| `fdl host repair [--to HOST]` | Rebuilds a lost or damaged version list (`datapackage.json`) from `releases/` records. Before replacing the index, checks active manifests, Iceberg catalogs, REST responses and referenced file presence and sizes. Does not rehash all data. |
| `fdl host unlock [--to HOST] [--stopped-owner UUID]` | Inspects an S3 writer lock. Supply the UUID of a confirmed stopped writer to release an unchanged lock |

For `ducklake fetch`, `url`, `export`, and `restore`, use a version number or commit ID; the first three default to `latest`. Each side of `diff` also accepts `latest`. Repeat `-m` on `commit`, `publish`, or `restore` for separate paragraphs.

Use version numbers for `expire`. `fdl host expire` prints what it would delete until you add `--yes`. Add `--resume` to finish an interrupted deletion. Deletion cannot be undone.

On migrated hosts, historical versions cannot be expired. Expiring a modern version removes its descriptor and dedicated Iceberg catalog and REST responses. All potentially shared data files, delete files, attachments and profiles stay in place.

## Offer an optional pinned DuckLake catalog

On the first push or publish, `--ducklake` builds `catalog/<commit>/metadata.db` before the public descriptor. Copy the current snapshot into the extension’s standard schema, omitting writer settings and commit messages. Share data Parquet with Iceberg and retain DuckLake delete files through existing recovery references. Compare SQL definitions in writer catalogs and treat definition-only edits as patches. A diff against an arbitrary URL never opens recovery databases. Expire the database with its pinned catalog.

[Offer an optional pinned DuckLake catalog](/creating/ducklake)
