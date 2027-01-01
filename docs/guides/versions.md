---
title: Versions
description: How FDL numbers versions, how to go back to an earlier one, and how to retire old or mistaken versions.
---

A commit ID identifies content. A version number is the label that `fdl publish` gives a commit in the version list. The latest version is the one with the highest number. Versions are only added: a number is never given twice, and a published version is never replaced.

Run the commands in the dataset directory with version numbers from your host. To follow the examples, copy the local `shop` folder from [Getting started](/getting-started) after publishing `1.1.1`. Include the hidden `.fdl` folder. Keep the original `shop` for [Reading](/guides/reading). Run these commands in the copy. The deletion examples permanently remove files from `site`.

## Version numbers

`fdl publish` compares the commit with the latest version and chooses the number:

| Level | Example changes |
| --- | --- |
| Major | Remove or rename a table or column, change a column type, change or remove a primary key, or remove a unique or foreign key |
| Minor | Add a table, column or key, add or remove a document, change a named file, or replace an upstream dataset |
| Patch | Update rows, edit a title or description, revise an existing document, or update the version of the same upstream dataset |

The default first version is `1.0.0`. After the first release, `--minor` and `--major` can only raise the number. If the meaning of a column changes but its type stays the same, publish the new commit with `fdl publish --major`.

## Publish a dataset during development

Use `fdl publish --minor` on the first release to start at `0.1.0` on that host. Subsequent runs of `fdl publish` stay on 0.x. A data-only update gives `0.1.1`. Removing a column next gives `0.2.0`. Both `fdl diff` and `fdl status` still identify breaking changes as `major`. Readers requesting `^0.1.0` will not automatically pick up `0.2.0`.

To release a stable version, publish a new commit with `fdl publish --major`. This assigns `1.0.0` and restores the usual numbering rules. Publishing an already released commit returns its existing number. Dataset versions are independent of the FDL CLI version.

## List the versions

`fdl status` shows the last commit, whether the host has it, and what the next commit would change. It commits nothing:

```console
$ fdl status
warning: datapackage.json/licenses: the dataset has no license
commit 01a2ab74-b478-7769-9ffd-311d87e296d5  Add Ueno on December 2
host default: published as 1.1.1, the latest
nothing to commit
```

When you add a column such as `region` to `main.sales`, `fdl status` shows `minor  main.sales.region: column added` under `changes not committed:`.

`fdl log` lists the versions with their commit IDs, times, authors, and messages, the newest first. Retired versions are marked `(expired)`. Legacy hosts published by earlier previews may also show `(withdrawn: REASON)`.

```console
$ fdl log
1.1.1  01a2ab74-b478-7769-9ffd-311d87e296d5  2026-12-25T00:42:47Z  Alice
    Add Ueno on December 2
1.1.0  01a2ab74-b108-76e0-8eb6-9311025c0484  2026-12-25T00:42:40Z  Alice
    Describe the sales table
1.0.0  01a2ab74-24a2-7329-a29c-a9b8f54c74f8  2026-12-25T00:42:31Z  Alice
    First sales
```

## See what changed

`fdl diff` prints the changes behind a version number. It takes version numbers, commit IDs, and `latest`. The ID of a local commit shows what publishing it would change. You can also compare two versions of any remote dataset without a local project using `--from URL`:

```console
$ fdl diff 1.1.0 latest
patch  main.sales: data changed, 3 to 4 rows
$ fdl diff --from https://data.example.org/shop/ 1.0.0 latest
```

Each line gives the level of one change. For example, if you also change the description of `amount`, the output includes `patch  main.sales.amount: description changed`. FDL uses the highest level unless you request a larger increase.

## Go back to an earlier version

To undo a bad version, publish the earlier content again under a new number:

```sh
fdl restore 1.1.0 -m "Remove the extra row in 1.1.1"
fdl publish
```

`fdl restore` makes a commit that reuses the data files on the host. It needs a reason, and records the restored commit as `fdl:restored`. `fdl publish` copies both to the version list, so readers and catalog UIs can see the correction history.

- The example publishes `1.1.2` with the three rows of `1.1.0`
- Restore writes named files to their original `fdl:sourcePath` locations and restores their declarations in `datapackage.json`. Commit local file edits first. When restoring these files, FDL recovers pinned inputs from the manifest. If the current dependency range still accepts the restored version at the same URL, FDL keeps the range. Otherwise it records the restored URL and version.
- With `--data-only`, descriptions and named files come from the latest version.
- With managed DuckLake, restore stops on uncommitted edits. To resume editing tables, FDL uses the saved catalog for the selected version and downloads missing data and deletion files. Before rebuilding, check the separately maintained table descriptions, import sources and external catalogs.

When you restore a version with named files, no tables and no saved catalog, FDL moves the current managed DuckLake database to `.fdl/restore-<HEAD>-<random>/metadata.db`. This preserves its history and keeps the current tables out of the restored package.

## Retire old versions or remove mistaken data

A host keeps every version until you decide otherwise. Use `fdl host expire` to delete the files of old versions or versions that hold data published by mistake. The latest version cannot expire: if the latest version holds mistaken data, first publish a clean version without that data, then expire the affected version(s). To expire several versions at once, separate their numbers with spaces.

```sh
fdl host expire 1.0.0
fdl host expire 1.0.0 --yes
```

The first command only prints what would be deleted. Deletion cannot be undone.

- `fdl host expire` deletes the version's Iceberg metadata, static REST endpoints, its commit manifest (`datapackage-<commit>.json`), and any data files, profiles, assets, and DuckLake catalog that are no longer referenced by any remaining version or unpublished pushed commit. Because the commit manifest holds column min/max bounds, deleting it ensures those bounds are removed from the host too
- Files that a remaining version or an unpublished pushed commit still reads are kept
- The entry stays in `datapackage.json` with the expiration timestamp in `fdl:expired` (and `hash` and `fdl:catalog` removed), so retired version numbers are never reused. `fdl diff`, `fdl restore`, `fdl ducklake fetch`, `fdl url`, `fdl push`, and `fdl publish` treat expired versions as unreadable
- While files are being deleted, `fdl push` and `fdl publish` refuse to write to the host. If the command stops halfway, confirm no other expire is running and pass `--resume --yes`
- The command refuses a host that also has versions written by FDL 0.50.x (`versions/`), since they may read the same files
- If you expired a version containing sensitive or mistakenly published data, also purge your CDN cache and remove any local copies in `.fdl/` or other storage

## Repair the version list

Every publication and expiration is also recorded under `releases/`. If `datapackage.json` is lost or damaged, rebuild it from the records:

```sh
fdl host repair
```

It deletes nothing. If versions had expired, it prints the `fdl host expire --resume` command to clean up any files that may have been left behind, and nothing can be published before that finishes.
