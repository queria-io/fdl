---
title: Versions
description: How FDL numbers versions, how to go back to an earlier one, and how to delete the data of versions.
---

A commit ID identifies content. A version number is the label that `fdl publish` gives a commit in the version list. The latest version is the one with the highest number. Versions are only added: a number is never given twice, and a published version is never replaced.

Run the commands in the dataset directory with version numbers from your host. To follow the examples, copy the local `shop` folder from [Getting started](/getting-started) after publishing `1.1.1`. Include the hidden `.fdl` folder. Keep the original `shop` for [Reading](/guides/reading). Run these commands in the copy. The deletion examples permanently remove files from `site`.

## Version numbers

`fdl publish` compares the commit with the latest version and chooses the number:

| Number | Goes up when | For readers |
| --- | --- | --- |
| Major | A table or column was removed, or a type changed | Queries need a review |
| Minor | A table or column was added, or a description or document changed | Queries keep working |
| Patch | Only the data changed | Queries keep working |

The first version is `1.0.0`. `--minor` and `--major` can only raise the number. If the meaning of a column changes but its type stays the same, publish the new commit with `fdl publish --major`.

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

`fdl log` lists the versions with their commit IDs, times, authors and messages, the newest first. Versions whose data was deleted are marked `(expired)` or `(withdrawn: REASON)`.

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

`fdl diff` prints the changes behind a number. It takes version numbers, commit IDs and `latest`. The ID of a local commit shows what publishing it would change.

```console
$ fdl diff 1.1.0 latest
patch  main.sales: data changed, 3 to 4 rows
```

Each line gives the level of one change. For example, if you also change the description of `amount`, the output includes `minor  main.sales.amount: description changed`. FDL uses the highest level unless you request a larger increase.

## Go back to an earlier version

To undo a bad version, publish the earlier content again under a new number:

```sh
fdl restore 1.1.0 -m "Remove the extra row in 1.1.1"
fdl publish
```

`fdl restore` makes a commit that reuses the data files on the host. It needs a reason, and records the restored commit as `fdl:restored`. `fdl publish` copies both to the version list, so that a page can tell readers about the versions in between.

- The example publishes `1.1.2` with the three rows of `1.1.0`
- With `--data-only`, the descriptions stay those of the latest version
- The dataset directory does not change. Fix the source before the next `fdl commit`, which would otherwise bring the bad content back

## Delete the data of old versions

A host keeps every version until you decide otherwise. To save storage, use `fdl expire` to delete the data of old versions. To expire several versions at once, separate their numbers with spaces.

```sh
fdl expire 1.0.0
fdl expire 1.0.0 --yes
```

The first command only prints what would be deleted. Deletion cannot be undone.

- Files that a remaining version reads are kept. So are the files of a pushed commit that has no version yet. The latest version cannot expire
- The versions stay in the list with the time in `fdl:expired`, and their manifests stay too, so `fdl diff` still works. `fdl restore`, `fdl fetch` and `fdl push` refuse them
- While files are being deleted, `fdl push` and `fdl publish` refuse to write to the host. If the command stops half way, make sure that it no longer runs and add `--resume`
- The command refuses a host that also has versions written by FDL 0.x (`versions/`), since they may read the same files

Manifests hold the minimum and maximum of columns. If the data must not stay public, use `fdl withdraw` instead.

## Delete data that must not stay public

`fdl withdraw` deletes the files of published versions, such as ones with personal data published by mistake. The latest version cannot be withdrawn, so first publish a version without the data. Then list the numbers of all versions that hold it, separated by spaces.

```sh
fdl withdraw 1.1.1
fdl withdraw 1.1.1 -m "Personal data published by mistake" --yes
```

The first command only prints what would be deleted. Files that a remaining version reads are kept and listed with that version: if they hold the data, withdraw that version too.

- The versions stay in the list with the reason in `fdl:withdrawn`, and their numbers are not used again. Their messages and authors stay as well, so keep the data out of them and out of the reason
- `commits/<ID>.json` is replaced by a record of the reason and the paths of the deleted files. `fdl push` refuses commits that read one of those paths
- Commits that were pushed but have no version are deleted too if they read a deleted file
- If the command stops half way, run it again. Until it has finished, `fdl push` and `fdl publish` refuse to write to the host
- Caches may keep the deleted files. Purge the CDN after withdrawing, and delete the data from the dataset directory, its `.fdl/` folder and other copies yourself

## Repair the version list

Every publication is also recorded in `releases/<version>.json`. If the version list is lost or damaged, make it again from the records:

```sh
fdl repair
```

It deletes nothing. If versions had expired, it prints the `fdl expire --resume` command that deletes what may be left of their data, and nothing can be published before that.
