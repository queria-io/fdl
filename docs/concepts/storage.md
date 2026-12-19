---
title: Builds and releases
---

[`fdl build`](/reference/cli#fdl-build) validates the dataset and saves a local commit. You can rebuild as often as you like without changing any published data.

A [tag](/concepts/versioning) gives a commit a version name. A release is the set of files FDL writes from that tagged commit for readers to use.

## From build to release

Run these commands in the [sample project](/guides/create), `coffee_shop/`, to write version `1.0.0` to a local directory.

```sh
fdl build
fdl tag 1.0.0
fdl publish ../releases/coffee_shop --tag 1.0.0
```

1. `fdl build` saves the tables and descriptions together and prints a commit ID. The local `dist/datapackage.json` has no `version`.
2. `fdl tag 1.0.0` names the current commit. The data and `dist/` stay unchanged.
3. `fdl publish` writes the tagged commit to `../releases/coffee_shop/versions/1.0.0/`. The release’s [`datapackage.json`](/concepts/datasets) contains `"version": "1.0.0"`.

Before tagging, you can inspect the build with [`fdl preview`](/reference/cli#fdl-preview). Even after another build, you can select the commit you reviewed with `fdl tag 1.0.0 --commit ID`.

## Build steps

1. FDL checks the project’s `datapackage.json` and pinned dependencies. If `fdl:scripts` defines a [`build` script](/guides/scripts), FDL runs it once.
2. FDL imports the CSV or Parquet files listed in `resources` and checks column names and types against the definition.
3. FDL validates the tables and descriptions and prepares Iceberg metadata. By default the commit includes [statistics and sample rows](/reference/profiles) and any configured search indexes.

Once all checks pass, FDL saves the commit and updates `dist/`. A failed build preserves the previous commit and `dist/`. Changes made by external scripts remain on disk.

### Run individual steps

Normally `fdl build` takes you through the commit. Run individual commands if you want to inspect the inputs along the way.

| Command | What it does |
| --- | --- |
| `fdl run build` | Runs only the project’s `build` script. |
| `fdl test` | Validates input files without saving a commit. |
| [`fdl commit`](/reference/cli#fdl-commit) | Imports changed inputs, validates the data and descriptions, and saves a commit. |

Neither `fdl test` nor `fdl commit` runs external scripts. Use `fdl run test` to run a project’s own `test` script.

## Share history or distribute a release

Use `fdl push` for collaboration and `fdl publish` for distribution. You can publish directly from a local commit without running `fdl push` first.

| Goal | Command | What you share |
| --- | --- | --- |
| Share history with collaborators | `fdl push` | The current branch’s commit history. Local tags and unsaved changes stay local. |
| [Publish to a registry](/guides/registry) | `fdl publish HANDLE/NAME` | The tagged release and a proposed catalog change. |
| [Publish directly to storage](/guides/share) | `fdl publish PREFIX` | The selected release and the files readers need, without a catalog listing. |

`fdl publish` sends no development history and never reruns build scripts. Destination permissions determine who can read the files. If the registry requires review, the release appears in the catalog after [approval and deployment](/concepts/registries).

To include a browser viewer, [`fdl export --site --tag 1.0.0`](/guides/site) writes the release and viewer to `site/`. Upload the site separately.

## Prepare tables for distribution

FDL reads files with DuckDB and tracks changes to tables with [DuckLake](https://ducklake.select/docs/stable/specification/introduction). Only one process at a time can update the working catalog, a local DuckDB file.

At commit time, FDL prepares Iceberg metadata for all tables from one DuckLake snapshot. During a build, `fdl preview` opens a saved commit.

At publication, FDL finalizes file references and hashes for the destination. Readers can identify the Parquet files and deletions to apply from the [release files](/spec/) without connecting to the working catalog.

## When can files be reused?

The repository and distribution can share storage. Keep development history private and grant readers access only to the files intended for distribution.

`fdl publish` can reuse compatible, immutable Parquet files if readers may access every row and column in them. If a file still contains deleted rows that must stay private, FDL writes a new file with only the permitted data.

Keep [shared files](/spec/storage) as long as any retained commit or release references them. Use a separate distribution copy if storage cannot guarantee retention or access controls.
