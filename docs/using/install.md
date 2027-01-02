---
title: Install and update packages
description: Install by name or URL, pin inputs and verify a shared build.
---

Count the days in a published calendar. [Install the CLI](/introduction/quick-start) and start in an empty folder. If Git has no `user.name`, set `FDL_AUTHOR_NAME` to your author name.

```sh
fdl init --name report
fdl install queria/calendar@1.2.1
fdl list
echo 'SELECT count(*) AS n FROM calendar.calendar.day' | fdl sql -
```

The table contains 26,663 rows. `fdl install` records a version. Queries fetch data on demand. To create your own table from a local CSV file, use [`fdl add`](/creating/import).

In `calendar.calendar.day`, the first `calendar` is the local alias. The publisher chose `calendar.day` as the table name. See [Query with SQL](/using/sql).

## Choose a name, URL and version

Use `owner/package` to install by name. The default registry is Queria. Set `--registry` or `FDL_REGISTRY` to use another registry. Each line below is an alternative.

```sh
fdl install queria/calendar
fdl install 'queria/calendar@^1' --name dates
fdl install demo/shop --registry https://data.example.org/packages/
fdl install https://data.example.org/packages/demo/shop/ --name shop --version '^1.0.0'
```

A first install without a version selects the latest active release and declares a `^` range starting there. The shorthand `^1` expands to `^1.0.0` and excludes 2.x. Direct URLs require `--name`. A named package generally uses the last component as its alias.

FDL writes the declaration to `datapackage.json` and records that declaration, resolved URL, dataset ID, version, commit and manifest SHA-256 in `fdl-lock.json`. Track both files in Git. See the [dependency specification](/spec/dependencies).

Dependency names must match `[a-z_][a-z0-9_]*` and cannot end with `_version`, `_manifest`, or `_token` (reserved for environment variable suffixes).

## Update and verify locked versions

- `fdl list` shows each declared dependency, its range, and its locked version
- `fdl install` resolves only unlocked or changed declarations without upgrading already-locked versions
- `fdl install --frozen` — Verification requires an existing `fdl-lock.json`. Check all dependency declarations against the lock before contacting any host, then verify the pinned releases and manifest hashes. Verification never creates or updates the file.
- `fdl update` (or `fdl update calendar`) upgrades locked versions to the newest published version matching each declared SemVer range
- `fdl uninstall calendar` removes the dependency from both `datapackage.json` and `fdl-lock.json`

A change to a pinned version alone can be recorded with `fdl commit`.

An exact pin such as `1.2.1` stays fixed on update. To allow newer 1.x versions, change the declaration with `fdl install 'queria/calendar@^1'`, then run `fdl update calendar`.

If FDL reports `dataset ID changed`, verify the publisher and new ID first. To accept a replacement for the alias `calendar`, run `fdl uninstall calendar`, then use `fdl install` with the verified package and version. `fdl remove` deletes a local table.

## Authenticated dependencies

Private upstream hosts are authenticated with per-dependency tokens or `~/.config/fdl/credentials.toml` — see [Private hosts and authentication](/publishing/authentication) and [Credentials](/spec/credentials):

- Set `FDL_DEP_<NAME>_TOKEN` (for example `FDL_DEP_CALENDAR_TOKEN`) in CI or shell environments. `FDL_TOKEN` is used for `--from` and `fdl mirror` and is never forwarded to dependencies
- Or configure credentials covering the dataset root using tokens, custom headers, or `credential_process` in `~/.config/fdl/credentials.toml` (permissions `0600`)
- Never write tokens or secrets into `datapackage.json` or `fdl-lock.json`
