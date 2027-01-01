---
title: Dependencies and lockfile
description: SemVer dataset dependencies in datapackage.json, the Git-tracked fdl-lock.json lockfile, and reproducible build commands.
---

FDL treats datasets as versioned packages. A dataset declares its upstream datasets with SemVer version ranges in `datapackage.json`, pins exact resolved commits and hashes in `fdl-lock.json`, and reads them remotely during builds without copying data files locally.

## Declaring dependencies

When a build needs a specific vocabulary release, pin the package in `dependencies` like any other input. A column can use `rdfType` without a package dependency.

Source and lock files use alias maps. In a published commit, the root `dependencies` array records pinned inputs. Each table’s `dependencies` array lists the aliases used to build it.

Run `fdl config migrate` to combine existing declarations and version 2 locks. Conflicting declarations or pins under one alias stop migration. Choose separate aliases and retry. Configure dependency credentials for private inputs.

```json
{
  "dependencies": {
    "places": "city/places@^2.0.0",
    "acme": {
      "url": "https://data.example.org/acme/",
      "version": "^1.0.0"
    }
  }
}
```

- Keys are local identifiers matching `[a-z_][a-z0-9_]*` and must **not** end with `_version`, `_manifest`, or `_token`. Those suffixes are reserved for the generated environment variables (`FDL_DEP_<NAME>_VERSION`, `FDL_DEP_<NAME>_MANIFEST`, and `FDL_DEP_<NAME>_TOKEN`) so names like `x` and `x_version` cannot collide. Both `dataset.json` and `lock.json` reject these suffixes.
- `url` is the dataset's reader URL (`https://`, `http://`, or `file://`) and must never contain credentials, queries or fragments.
- `version` accepts exact `1.2.3`, `^1.2.3`, `~1.2.3`, `*`, or comma-separated comparisons such as `>=1.0.0, <2.0.0`. Comparisons allow `=`, `>`, `>=`, `<` and `<=`. Each version uses three nonnegative integers up to 9007199254740991 without leading zeros, prerelease labels or build metadata. Stored declarations reject abbreviated versions such as `1.*` or `^1` and the selector `latest`.
- Because `fdl publish` bumps the major version on breaking schema changes, `^2.0.0` tracks compatible minor and patch updates while preventing unexpected breaking changes.

## Lockfile (`fdl-lock.json`)

`fdl-lock.json` lives at the dataset repository root and is intended to be committed to Git for reproducible builds. It conforms to `https://fdl.queria.io/schemas/v2/lock.json`.

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/lock.json",
  "lockfileVersion": 2,
  "dependencies": {
    "places": {
      "url": "https://data.queria.io/datasets/city/places/",
      "requested": "city/places@^2.0.0",
      "id": "0199a000-0000-7000-8000-000000000001",
      "version": "2.1.3",
      "commit": "019b57a1-0000-7000-8000-000000000001",
      "hash": "sha256:..."
    },
    "acme": {
      "url": "https://data.example.org/acme/",
      "requested": {"url": "https://data.example.org/acme/", "version": "^1.0.0"},
      "id": "0198a000-0000-7000-8000-000000000001",
      "version": "1.0.0",
      "commit": "019a0000-0000-7000-8000-000000000001",
      "hash": "sha256:..."
    }
  }
}
```

- Each dependency in lock format 2 contains exactly `requested`, `url`, `id`, `version`, `commit` and `hash`. The original declaration is stored as `requested`. Use separate aliases for different releases of a package.
- `fdl env` and `fdl run` check both files offline. `fdl lock --verify` follows the manifest path in the version list, verifies the hash and identity online, and never writes the lock.
- To replace an older lock, record the pinned releases first. Select the same versions explicitly and compare commits and hashes. Recreating a lock from ranges can select newer releases.
- Resolution skips versions marked `fdl:expired` or `fdl:withdrawn` and picks the highest remaining version matching `requested`.

## Commands

Dependency resolution, update and build execution are separate operations:

| Command | Behavior |
| --- | --- |
| `fdl add <name> <url> [--version <req>]` | Adds or updates a declaration in `datapackage.json` and resolves it into `fdl-lock.json` |
| `fdl remove <name>` | Removes a declaration from `datapackage.json` and `fdl-lock.json` |
| `fdl list` | Lists declared dependencies and their locked versions |
| `fdl lock [--verify]` | Resolves only unlocked or changed declarations into `fdl-lock.json`, keeping existing locked entries untouched. `--verify` checks locked hashes and availability online  Verification requires an existing `fdl-lock.json`. Check all dependency declarations against the lock before contacting any host, then verify the pinned releases and manifest hashes. Verification never creates or updates the file. |
| `fdl update [name...]` | Re-resolves named (or all) declarations to the highest version matching their SemVer ranges and updates `fdl-lock.json` |
| `fdl env` | Reads `fdl-lock.json` offline and prints environment variables for build tools (such as `$GITHUB_ENV`) |
| `fdl run -- <command...>` | Reads `fdl-lock.json` offline, injects the dependency environment variables, and executes `<command...>` |

## Build environment variables

For each dependency `<name>` (uppercased as `<NAME>`), `fdl env` and `fdl run` expose:

| Variable | Value |
| --- | --- |
| `FDL_DEP_<NAME>` | Pinned Iceberg REST catalog endpoint (`https://…/rest/<commit>`). The host must support REST to use it |
| `FDL_DEP_<NAME>_MANIFEST` | Full URL of the pinned commit manifest (`https://…/datapackage-<commit>.json`) |
| `FDL_DEP_<NAME>_VERSION` | Exact locked SemVer version (e.g., `2.1.3`) |

Offline manifest URLs assume the current layout. For legacy manifests, follow the version list entry’s `path`.

Builds read data directly over HTTP using these pinned endpoints; FDL does not maintain a local data cache.

## Commit integrity and CI workflows

- `fdl commit` verifies that `fdl-lock.json` matches every entry in `datapackage.json` (same URLs, locked version satisfies `version`, no missing or stale lock entries) and copies the resolved versions into `dependencies` of the commit manifest using the same `version` and `commit` keys as `fdl-lock.json` (not `fdl:version` or `fdl:commit`):

```json
{
  "dependencies": [
    {
      "name": "places",
      "url": "https://data.queria.io/datasets/city/places/",
      "id": "0199a000-0000-7000-8000-000000000001",
      "version": "2.1.3",
      "commit": "019b57a1-0000-7000-8000-000000000001",
      "hash": "sha256:..."
    }
  ]
}
```

- **Reproducible CI builds** run `fdl run -- <build>` directly against the committed `fdl-lock.json`.
- **Scheduled auto-tracking CI builds** run `fdl update && fdl run -- <build> && fdl commit` to pick up compatible updates within declared SemVer ranges automatically.

## Static registry resolution

`fdl add [ALIAS] OWNER/DATASET[@REQ]` resolves a name to a dataset root URL and locks it like a direct URL. A registry is a base URL serving multiple datasets. It needs no additional index file or notification API.

```sh
export FDL_REGISTRY=https://data.example.org/packages/
fdl log --from city/calendar
fdl url --from city/calendar 1.0.0 --sql
fdl add city/calendar@1.0.0
fdl add holidays city/calendar@^1.0.0 --registry https://other.example.org/
```

- An explicit `--registry` overrides `FDL_REGISTRY`. When neither is set, names go to Queria (`https://data.queria.io/datasets/`). Set a private base before resolving private names. Lookup errors never trigger a retry on another registry. Use HTTP(S) or a local file URL without credentials, query or fragment.
- The first name resolves to `https://data.example.org/packages/city/calendar/`. Both parts start with a letter, digit or underscore and continue with letters, digits, underscores, hyphens or dots. Names are ASCII and case sensitive. Publishers serve a regular dataset at that URL.
- DATASET supplies the local dependency name unless an alias is given. Use an explicit alias if DATASET is not a valid dependency name. Remove an existing alias before binding it by name to a different URL or dataset ID.
- A dependency suffix `@1.0.0` means exact, `@^1.0.0` means compatible. Omitting the suffix or using `@latest` records a caret range based on the latest active stable release. A full version such as `--version 1.0.0` is also exact. Do not combine it with a suffix.
- Names also work with `--from` on `log`, `url`, `diff` and `export`, and as the URL of `mirror`. Use the existing version arguments of these commands.
- Default registry declarations store the package name and range. Other hosts use explicit URL objects. Locks always contain the resolved URL. Changing the environment does not redirect updates. Direct URLs ignore the environment and reject an explicit `--registry`. No other registry is tried on failure. Authentication follows the same rules as for a direct URL. Configure only trusted bases.
