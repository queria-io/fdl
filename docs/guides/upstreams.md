---
title: Dependencies
description: Declare upstream dataset dependencies with SemVer ranges, lock exact versions in fdl-lock.json, and run reproducible builds.
---

A dataset can depend on other published FDL datasets — just like a package declares dependencies in `package.json` and pins them in a lockfile.

This guide uses the `shop` dataset from [Getting started](/getting-started) through version `1.1.1`. Run `fdl serve` in `shop` and leave it running. Open another terminal in an empty folder. This guide uses the DuckDB 2.0 CLI.

If Git’s `user.name` is unset, set `FDL_AUTHOR_NAME` to the author name you want to publish.

## Declare and lock a dependency

Create a new dataset of sales totals and add `shop` as a dependency with a SemVer range:

```sh
mkdir totals && cd totals
fdl init
fdl add shop http://localhost:8000/ --version "^1.0.0"
```

`fdl add` updates `datapackage.json`:

```json
{
  "dependencies": {
    "shop": {
      "url": "http://localhost:8000/",
      "version": "^1.0.0"
    }
  }
}
```

FDL writes the declaration, resolved URL, dataset ID, version, commit ID and manifest SHA-256 to `fdl-lock.json`.

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/lock.json",
  "lockfileVersion": 2,
  "dependencies": {
    "shop": {
      "url": "http://localhost:8000/",
      "id": "…",
      "version": "1.1.1",
      "commit": "01a2ab74-…",
      "requested": {"url": "http://localhost:8000/", "version": "^1.0.0"},
      "hash": "sha256:…"
    }
  }
}
```

Commit `fdl-lock.json` to Git alongside `datapackage.json` so every CI run and collaborator builds against the exact same upstream snapshot.

Dependency names must match `[a-z_][a-z0-9_]*` and cannot end with `_version`, `_manifest`, or `_token` (reserved for environment variable suffixes).

## Run a build with locked inputs

`fdl env` reads `fdl-lock.json` offline and prints environment variables for every locked dependency:

```sh
fdl env
```

```
FDL_DEP_SHOP=http://localhost:8000/rest/01a2ab74-…
FDL_DEP_SHOP_MANIFEST=http://localhost:8000/datapackage-01a2ab74-….json
FDL_DEP_SHOP_VERSION=1.1.1
```

Use `fdl run -- <command>` to inject those variables directly into your build script, DuckDB, dbt, or Python job:

```sh
fdl run -- sh -c '
  duckdb -c "
    INSTALL iceberg; LOAD iceberg;
    ATTACH '\''x'\'' AS shop (TYPE iceberg, ENDPOINT '\''$FDL_DEP_SHOP'\'',
      AUTHORIZATION_TYPE '\''none'\'', ACCESS_DELEGATION_MODE '\''none'\'', DEFAULT_SCHEMA '\''main'\'');
    COPY (SELECT store, sum(amount) AS total FROM shop.main.sales
          GROUP BY store ORDER BY store) TO '\''totals.csv'\'' (HEADER);
  "
'
cat totals.csv
fdl table add totals.csv
fdl commit -m "Build totals from shop 1.1.1"
```

`cat totals.csv` prints:

```csv
store,total
Shibuya,2700
Ueno,1750
```

Stop `fdl serve` with Ctrl+C in the first terminal.

The commit manifest records each dependency's `name`, `url`, `id`, `version`, `commit`, and `hash` under `dependencies`.

## Update and verify locked versions

- `fdl list` shows each declared dependency, its range, and its locked version
- `fdl lock` resolves only unlocked or changed declarations without upgrading already-locked versions
- `fdl lock --verify` checks that `fdl-lock.json` matches `datapackage.json` and that the pinned manifests on the remote hosts still match their recorded SHA-256 hashes (useful in CI)
- `fdl update` (or `fdl update shop`) upgrades locked versions to the newest published version matching each declared SemVer range
- `fdl remove shop` removes the dependency from both `datapackage.json` and `fdl-lock.json`

A lockfile update alone produces `nothing to commit`; the new upstream version is recorded with the next change to your data or descriptions.

## Entity definitions from another dataset

Declare both data and vocabulary packages in `dependencies`. Lock the same six fields for every input. FDL preserves column `entity` and package `entities` metadata. Consumers resolve identifiers and check for missing or conflicting definitions.

```sh
fdl add entities https://data.example.org/entities/ --version "^1.0.0"
```

Run `fdl config migrate` to combine existing declarations and version 2 locks. Conflicting declarations or pins under one alias stop migration. Choose separate aliases and retry. Configure dependency credentials for private inputs.

## Authenticated dependencies

Private upstream hosts are authenticated with per-dependency tokens or `~/.config/fdl/credentials.toml` — see [Private hosts and authentication](/guides/authentication) and [Credentials](/spec/credentials):

- Set `FDL_DEP_<NAME>_TOKEN` (for example `FDL_DEP_SHOP_TOKEN`) in CI or shell environments. `FDL_TOKEN` is only sent to `--from` hosts and is never forwarded to dependencies
- Or configure URL-scoped tokens, custom headers, or `credential_process` in `~/.config/fdl/credentials.toml` (permissions `0600`)
- Never write tokens or secrets into `datapackage.json` or `fdl-lock.json`
