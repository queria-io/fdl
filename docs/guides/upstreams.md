---
title: Dependencies
description: Declare upstream dataset dependencies with SemVer ranges, lock exact versions in fdl-lock.json, and run reproducible builds.
---

A dataset can depend on other published FDL datasets — just like a package declares dependencies in `package.json` and pins them in a lockfile.

Serve the published shop package through version 1.1.1 at http://localhost:8000/ with a static HTTP server. Start in a new directory.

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

`fdl run` checks the lock offline. To verify the upstream host as well, run `fdl lock --verify` first.

```sh
fdl run -- python build.py
fdl run -- dbt build
```

In `build.py`, read the pinned `shop` input and local output paths.

```python
import os
from pathlib import Path

catalog = Path(os.environ["FDL_WORKING"])
data_path = os.environ["FDL_DATA_PATH"]
shop = os.environ["FDL_DEP_SHOP"]
manifest = os.environ["FDL_DEP_SHOP_MANIFEST"]
```

Use `env_var('FDL_WORKING')`, `env_var('FDL_DATA_PATH')` and `env_var('FDL_DEP_SHOP')` in your dbt profile or models. Your build tool opens connections and creates tables. [Environment variables](/reference/cli)

## Update and verify locked versions

- `fdl list` shows each declared dependency, its range, and its locked version
- `fdl lock` resolves only unlocked or changed declarations without upgrading already-locked versions
- `fdl lock --verify` — Verification requires an existing `fdl-lock.json`. Check all dependency declarations against the lock before contacting any host, then verify the pinned releases and manifest hashes. Verification never creates or updates the file.
- `fdl update` (or `fdl update shop`) upgrades locked versions to the newest published version matching each declared SemVer range
- `fdl remove shop` removes the dependency from both `datapackage.json` and `fdl-lock.json`

A lockfile update alone produces `nothing to commit`; the new upstream version is recorded with the next change to your data or descriptions.

## Authenticated dependencies

Private upstream hosts are authenticated with per-dependency tokens or `~/.config/fdl/credentials.toml` — see [Private hosts and authentication](/guides/authentication) and [Credentials](/spec/credentials):

- Set `FDL_DEP_<NAME>_TOKEN` (for example `FDL_DEP_SHOP_TOKEN`) in CI or shell environments. `FDL_TOKEN` is only sent to `--from` hosts and is never forwarded to dependencies
- Or configure URL-scoped tokens, custom headers, or `credential_process` in `~/.config/fdl/credentials.toml` (permissions `0600`)
- Never write tokens or secrets into `datapackage.json` or `fdl-lock.json`
