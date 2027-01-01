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
fdl dep add shop http://localhost:8000/ --version "^1.0.0"
```

`fdl dep add` updates `datapackage.json`:

```json
{
  "fdl:dependencies": {
    "shop": {
      "url": "http://localhost:8000/",
      "version": "^1.0.0"
    }
  }
}
```

And writes `fdl-lock.json` pinning the exact version, commit ID, manifest path, SHA-256 hash, and REST catalog endpoint:

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/lock.json",
  "lockfileVersion": 1,
  "dependencies": {
    "shop": {
      "url": "http://localhost:8000/",
      "requested": "^1.0.0",
      "id": "0199a000-0000-7000-8000-000000000001",
      "version": "1.1.1",
      "commit": "01a2ab74-0000-7000-8000-000000000001",
      "path": "datapackage-01a2ab74-0000-7000-8000-000000000001.json",
      "hash": "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
      "catalog": "http://localhost:8000/rest/01a2ab74-0000-7000-8000-000000000001"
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
FDL_DEP_SHOP=http://localhost:8000/rest/01a2ab74-0000-7000-8000-000000000001
FDL_DEP_SHOP_MANIFEST=http://localhost:8000/datapackage-01a2ab74-0000-7000-8000-000000000001.json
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

The commit manifest records each dependency's `name`, `url`, `id`, `version`, `commit`, and `hash` under `fdl:dependencies`.

## Update and verify locked versions

- `fdl dep list` shows each declared dependency, its range, and its locked version
- `fdl lock` resolves only unlocked or changed declarations without upgrading already-locked versions
- `fdl lock --verify` checks the existing lock against the declarations and published manifests without changing it. A missing or inconsistent lock fails CI. After editing declarations, run `fdl lock` locally, review the diff and commit it
- `fdl update` (or `fdl update shop`) upgrades locked versions to the newest published version matching each declared SemVer range
- `fdl dep remove shop` removes the dependency from both `datapackage.json` and `fdl-lock.json`

A lockfile update alone produces `nothing to commit`; the new upstream version is recorded with the next change to your data or descriptions.

## Entity definitions from another dataset

To reuse entity identifiers defined in another dataset without depending on its table data, pass `--definitions`:

```sh
fdl dep add entities https://data.example.org/entities/ --version "^1.0.0" --definitions
```

This writes to `fdl:definitions` in `datapackage.json` and `definitions` in `fdl-lock.json`. You can list a dataset under both `fdl:dependencies` and `fdl:definitions` if you use both its data and its entity definitions.

## Authenticated dependencies

Private upstream hosts are authenticated with per-dependency tokens or `~/.config/fdl/credentials.toml` — see [Private hosts and authentication](/guides/authentication) and [Credentials](/spec/credentials):

- Set `FDL_DEP_<NAME>_TOKEN` (for example `FDL_DEP_SHOP_TOKEN`) in CI or shell environments. `FDL_TOKEN` is only sent to `--from` hosts and is never forwarded to dependencies
- Or configure URL-scoped tokens, custom headers, or `credential_process` in `~/.config/fdl/credentials.toml` (permissions `0600`)
- Never write tokens or secrets into `datapackage.json` or `fdl-lock.json`
