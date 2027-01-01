---
title: Commands
description: Every command and environment variable of the fdl CLI, with what it reads and writes.
---

Run commands in the directory with the source `datapackage.json`. To run a command from elsewhere, such as in a script, put `-C DIR` or `--dir DIR` before the command, as with `git -C`. Use `-h` or `--help` to display help. Use `fdl -V` or `fdl --version` to print the CLI version.

For example, run `fdl table --help` to list table commands and `fdl table add --help` to see how to add a table.

Use `--to HOST` to select a host in `.fdl/config.json`. FDL uses the only host or the one named `default` if you omit it. With `--from URL`, `fdl log`, `fdl url`, `fdl diff`, and `fdl export` read a dataset over HTTP without a local project. Private hosts are authenticated via `FDL_TOKEN` or `~/.config/fdl/credentials.toml` (see [Credentials](/spec/credentials)).

Run `fdl add queria/calendar` to add a dependency from Queria, the default registry. Use `--registry` to select another [static registry](/spec/dependencies). Use `fdl table add` to import a local table.

## Make a dataset

| Command | What it does |
| --- | --- |
| `fdl init [--name NAME]` | Creates `datapackage.json`, `README.md`, and `.gitignore` in the current folder. The dataset name defaults to the folder name in lowercase |
| `fdl table` | Groups the commands for importing and removing tables |
| `fdl table add FILE [--name [SCHEMA.]TABLE] [--type COLUMN=TYPE]... [--encoding ENCODING]` | Imports a CSV, JSON, or Parquet file as a qualified `<schema>.<table>` table. Supports nested `STRUCT`/`LIST`/`MAP` and `JSON` columns, assigns stable field IDs, and records Parquet footer statistics. `--encoding` takes the encoding of non-UTF-8 text such as `shift_jis` |
| `fdl table remove TABLE` | Takes a table out of the next commit. Published versions keep it |
| `fdl check` | Validates identifiers, [descriptions](/reference/descriptions), and table references, then lists the documents, table titles, column counts, described columns, guides, and keys |
| `fdl status [--to HOST]` | Shows the last commit, whether the host has it, and the changes that are not committed |
| `fdl export [--from URL \| --to HOST] [VERSION] [--meta-only] [-o FILE \| --out-dir DIR]` | Outputs a normalized FDL manifest to stdout or `-o FILE`, or writes a host-identical `datapackage.json` + `assets/<sha256>` bundle to `--out-dir DIR`. With `--meta-only`, exports descriptions without local data files |

## Publish

| Command | What it does |
| --- | --- |
| `fdl host` | Groups the commands for adding and listing hosts |
| `fdl host add [STORE] [--url URL] [--name NAME]` | Adds a place to publish the dataset to. `STORE` is the folder or `s3://` address where FDL writes files (default `site`). `URL` is where readers get them (default `http://localhost:8000/` for a folder). `NAME` is for `--to` when there are several hosts |
| `fdl host list` | Lists the hosts with their URLs and stores |
| `fdl host remove NAME` | Removes the local entry. Published files stay in place |
| `fdl config show` | Prints settings for this checkout as JSON |
| `fdl config ducklake CATALOG [--path PREFIX]` | Uses an external DuckLake catalog. The data prefix on the host defaults to `tables/` |
| `fdl config dbt MANIFEST [--sql] [--import-constraints]` | Sets the dbt manifest and replaces both options. Include each flag you want to keep |
| `fdl config unset ducklake` / `fdl config unset dbt` | Clears one setting without deleting the input files |
| `fdl config listing --hide-undescribed` / `fdl config unset listing` | Hide undescribed tables from listings or restore the default |
| `fdl config migrate` | Temporary. Run once per existing checkout to preserve the UUID under `id` and move host, DuckLake, dbt and listing settings into local configuration. Conflicting IDs stop migration. Keep this command out of builds and CI. |
| `fdl publish [--to HOST] [-m MESSAGE \| --message MESSAGE]... [--data-only \| --meta-only] [--minor \| --major] [COMMIT]` | Commits changes if needed, pushes to the host, assigns a SemVer version number, and makes it the latest. Prints `nothing to publish` if nothing changed |
| `fdl commit [--data-only \| --meta-only] [--to HOST] [-m MESSAGE \| --message MESSAGE]...` | Freezes the dataset, or one part of it, into an immutable commit and prints its ID (for reviewing with `fdl diff` before publishing or publishing parts separately). Changes since the previous commit go to stderr |
| `fdl push [--to HOST] [COMMIT]` | Copies a commit to a host and writes its Iceberg v3 metadata and static REST endpoints |
| `fdl serve [--to HOST]` | Serves the local folder of a host at its URL, which must be on this computer (such as `http://localhost:8000/`) |
| `fdl ducklake` | Groups the commands for DuckLake catalogs |
| `fdl ducklake fetch [--to HOST] [--pushed \| VERSION]` | Fetches the DuckLake catalog of a published version, or of the last pushed commit if it builds on the latest version, to continue building on it |

If a local commit is pending, `fdl publish` retries it only when the working contents match. Differences or inspection errors stop publication. Use `fdl publish COMMIT` to select the frozen contents or run `fdl commit` first to include edits. `-m` only describes a newly created commit. For a partial release with a pending commit, run `fdl commit --data-only` or `fdl commit --meta-only` first and publish the resulting ID. `COMMIT` cannot be combined with `-m`, `--data-only`, or `--meta-only`. `--data-only` keeps the descriptions of the latest version; `--meta-only` keeps its data. Use `publish --minor` for at least a minor increase or `--major` for a major increase. Use `publish --minor` on the first release to start at `0.1.0`. Breaking changes then increase the minor version until you publish a new commit with `--major` to reach `1.0.0`.

Use `fdl export` for the working description. A version requires `fdl export --to HOST VERSION` or `fdl export --from URL VERSION`. An unavailable version fails without writing output.

## Dependencies

See [Dependencies](/guides/upstreams) and [the dependency specification](/spec/dependencies).

| Command | What it does |
| --- | --- |
| `fdl add [NAME] OWNER/DATASET[@REQ] [--registry BASE]` | Resolve a name and lock the resulting URL dependency |
| `fdl add NAME URL [--version RANGE]` | Declares a dependency in `datapackage.json` and resolves it into `fdl-lock.json` |
| `fdl remove NAME` | Removes a dependency from `datapackage.json` and `fdl-lock.json` |
| `fdl list` | Lists declared dependencies with their ranges and locked versions |
| `fdl lock [--verify]` | Resolves unlocked or changed declarations into `fdl-lock.json` without upgrading already-locked entries. `--verify` checks that `fdl-lock.json` matches `datapackage.json` and the remote hosts  Verification requires an existing `fdl-lock.json`. Check all dependency declarations against the lock before contacting any host, then verify the pinned releases and manifest hashes. Verification never creates or updates the file. |
| `fdl update [NAME...]` | Updates all or named locked entries to the newest published version matching their declared SemVer range |
| `fdl env` | Prints `FDL_DEP_<NAME>`, `FDL_DEP_<NAME>_MANIFEST`, and `FDL_DEP_<NAME>_VERSION` from `fdl-lock.json` (offline) |
| `fdl run -- COMMAND [ARGS...]` | Runs a command with the `FDL_DEP_<NAME>*` variables from `fdl-lock.json` injected into its environment |

## Work with versions

| Command | What it does |
| --- | --- |
| `fdl log [--to HOST \| --from URL]` | Lists the published versions, newest first |
| `fdl mirror URL DIRECTORY [--version VERSION] [--interval-ms MS]` | [Mirror one release](/guides/reading#read-offline) for local queries. Prints JSON with the commit ID and the number of distinct data, delete, asset and profile files |
| `fdl url [--to HOST \| --from URL] [--sql] [VERSION]` | Prints where to read a version, or the DuckDB `ATTACH` SQL |
| `fdl diff [--to HOST \| --from URL] OLD NEW` | Shows what changed between two versions or commits |
| `fdl repackage --to HOST (-m REASON \| --message REASON)...` | Creates a local commit in the current format using the latest published data and descriptions |
| `fdl restore [--to HOST] [--data-only] VERSION (-m REASON \| --message REASON)...` | Commits the content of an earlier version again. With `--data-only`, keeps the latest descriptions |
| `fdl expire [--to HOST] VERSION... [--yes] [--resume]` | Deletes the data, Iceberg metadata, profiles, unreferenced assets, and commit manifests of retired versions |
| `fdl repair [--to HOST]` | Rebuilds a lost or damaged version list (`datapackage.json`) from `releases/` records |
| `fdl unlock [--to HOST] [--stopped-owner UUID]` | Inspects an S3 writer lock. Supply the UUID of a confirmed stopped writer to release an unchanged lock |

`fdl repackage --to HOST -m "Update descriptor"` reads the latest published version and creates a local commit that excludes working changes. The dataset ID must match the host. If the manifest is already at `datapackage-<ID>.json` with `$schema` set to `https://fdl.queria.io/schemas/v2/manifest.json`, the command prints `nothing to repackage` even if the tables still include `fdl:files`.

If the command prints a new commit ID, check it with `fdl diff --to HOST latest ID`. To write to the host, run `fdl push --to HOST ID` and `fdl publish --to HOST ID` separately. If another version is published in the meantime, create the commit again from the new latest version.

For `ducklake fetch`, `url`, `export`, and `restore`, use a version number or commit ID; the first three default to `latest`. Each side of `diff` also accepts `latest`. Repeat `-m` on `commit`, `publish`, or `restore` for separate paragraphs.

Use version numbers for `expire`. `fdl expire` prints what it would delete until you add `--yes`. Add `--resume` to finish an interrupted deletion. Deletion cannot be undone.

## Environment variables

| Variable | Used for |
| --- | --- |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` | Credentials for an `s3://` store |
| `AWS_PROFILE`, `AWS_CONFIG_FILE`, `AWS_SHARED_CREDENTIALS_FILE` | AWS configuration used when `AWS_ACCESS_KEY_ID` is not set |
| `AWS_REGION` | Region of the store (`auto` for Cloudflare R2) |
| `AWS_ENDPOINT_URL` | S3 API endpoint of a provider other than Amazon S3, without the bucket or prefix |
| `FDL_AUTHOR_NAME`, `FDL_AUTHOR_EMAIL` | Author recorded in a commit. The name falls back to Git's `user.name`; the email is recorded only when set |
| `FDL_REGISTRY` | Base URL for `OWNER/DATASET`. Defaults to Queria. Overridden by `--registry`. Direct URLs and saved dependencies ignore it. |
| `FDL_TOKEN` | Bearer token sent only to the host named by `--from` or `fdl mirror` (never to dependencies) |
| `FDL_DEP_<NAME>_TOKEN` | Bearer token for a specific dependency named `<name>` (uppercase) |
| `FDL_CREDENTIALS_FILE` | Path to the HTTP credentials file (default `~/.config/fdl/credentials.toml`, permissions `0600` on Unix) |
