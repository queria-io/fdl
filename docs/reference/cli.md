---
title: Commands
description: Every command of the fdl CLI, with what it reads and writes.
---

Run commands in the directory with the source `datapackage.json`. To run a command from elsewhere, such as in a script, put `-C DIR` or `--dir DIR` before the command, as with `git -C`. Add `-h` for a summary or `--help` for full help on any command. Use `fdl -V` or `fdl --version` to print the CLI version.

| Command | What it does |
| --- | --- |
| `fdl help [COMMAND]` | Shows help for FDL or a command |
| `fdl host help [COMMAND]` | Shows help for host commands |

Use `--to HOST` to select a host under `fdl:publish`. FDL uses the only host or the one named `default` if you omit it. With `--from URL`, `fdl log` and `fdl url` read a dataset without a local project. Use the host’s reader URL, accessible without credentials.

## Make a dataset

| Command | What it does |
| --- | --- |
| `fdl init [--name NAME]` | Creates `datapackage.json`, `README.md` and `.gitignore` in the current folder. The dataset name defaults to the folder name in lowercase |
| `fdl add FILE [--name [SCHEMA.]TABLE] [--type COLUMN=TYPE]... [--encoding ENCODING]` | Imports a CSV, JSON or Parquet file as a table. The data file is named after its content. The name and the types are found from the file if you leave them out. `--encoding` takes the encoding of text that is not UTF-8, such as `shift_jis` |
| `fdl remove TABLE` | Takes a table out of the next commit. Published versions keep it |
| `fdl check` | Validates identifiers, [descriptions](/reference/descriptions) and table references, and lists the documents that the next commit would distribute |
| `fdl status [--to HOST]` | Shows the last commit, whether the host has it, and the changes that are not committed |
| `fdl preview` | Shows titles, column counts, described columns and guides |

## Publish

| Command | What it does |
| --- | --- |
| `fdl host` | Groups the commands for adding and listing hosts |
| `fdl host add [STORE] [--url URL] [--name NAME]` | Adds a place to publish the dataset to. `STORE` is the folder or `s3://` address where FDL writes the files, and `site` if you leave it out. `URL` is where readers get them: `http://localhost:8000/` for a folder if you leave it out. `NAME` is for `--to`, if there are several hosts |
| `fdl host list` | Lists the hosts with their URLs and stores |
| `fdl commit [--data-only \| --meta-only] [--to HOST] [-m MESSAGE \| --message MESSAGE]...` | Freezes the dataset, or one part of it, into an immutable commit and prints its ID. What changed since the previous commit goes to the standard error |
| `fdl push [--to HOST] [COMMIT]` | Copies a commit to a host and writes its Iceberg metadata |
| `fdl publish [--to HOST] [--minor \| --major] [COMMIT]` | Gives a commit a version number and makes it the latest. Pushes the commit first if the host does not have it |
| `fdl serve [--to HOST]` | Serves the local folder of a host at its URL, which must be on this computer, such as `http://localhost:8000/` |
| `fdl fetch [--to HOST] [--pushed \| VERSION]` | Fetches the DuckLake catalog of a published version, or of the last pushed commit if it builds on the latest version, to build on it |
| `fdl pin` | Records the latest versions of [upstream and definition datasets](/guides/upstreams) for the next commit |

`commit --data-only` keeps the descriptions of the latest version. `commit --meta-only` keeps its data. Both `push` and `publish` use the last local commit if you omit the commit ID. Use `publish --minor` for at least a minor increase or `--major` for a major increase.

## Work with versions

| Command | What it does |
| --- | --- |
| `fdl log [--to HOST \| --from URL]` | Lists the published versions, the newest first |
| `fdl url [--to HOST \| --from URL] [--sql] [VERSION]` | Prints where to read a version, or the SQL that reads it with DuckDB |
| `fdl diff [--to HOST] OLD NEW` | Shows what changed between two versions |
| `fdl restore [--to HOST] [--data-only] VERSION (-m REASON \| --message REASON)...` | Commits the content of an earlier version again. With `--data-only`, keeps the latest descriptions |
| `fdl expire [--to HOST] VERSION... [--yes] [--resume]` | Deletes the data of old versions |
| `fdl withdraw [--to HOST] VERSION... [--yes (-m REASON \| --message REASON)]` | Deletes the data of versions that must not stay public |
| `fdl repair [--to HOST]` | Makes a lost or damaged version list again |
| `fdl mirror [--per-minute N] URL DESTINATION [VERSION]` | Copies a published version to a store of your own. The default limit is 200 files per minute |

For `fetch`, `url`, `mirror` and `restore`, use a version number or commit ID. The first three default to `latest`. Each side of `diff` also accepts `latest`. Repeat `-m` on `commit` or `restore` for separate paragraphs.

Use version numbers for `expire` and `withdraw`. Add `--resume` to `expire` to finish an interrupted deletion. Readers can see the reason you give for a withdrawal.

`fdl expire` and `fdl withdraw` only print what they would delete until you add `--yes`. Deletion cannot be undone.

## Environment variables

| Variable | Used for |
| --- | --- |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` | Credentials for an `s3://` store |
| `AWS_PROFILE`, `AWS_CONFIG_FILE`, `AWS_SHARED_CREDENTIALS_FILE` | AWS configuration that gives the credentials when `AWS_ACCESS_KEY_ID` is not set |
| `AWS_REGION` | Region of the store. `auto` for Cloudflare R2 |
| `AWS_ENDPOINT_URL` | S3 API endpoint of a provider other than Amazon S3, without the bucket or prefix |
| `FDL_AUTHOR_NAME`, `FDL_AUTHOR_EMAIL` | Author recorded in a commit. The name falls back to Git's `user.name`. The address is recorded only if you set it |
