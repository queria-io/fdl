---
title: Dependencies and lockfile
description: SemVer dataset dependencies in datapackage.json, the Git-tracked fdl-lock.json lockfile, and reproducible build commands.
---

FDL treats datasets as versioned packages. A dataset declares its upstream datasets with SemVer version ranges in `datapackage.json`, pins exact resolved commits and hashes in `fdl-lock.json`, and reads them remotely during builds without copying data files locally.

## Declaring dependencies

Declare data dependencies under `fdl:dependencies` and external entity-definition datasets under `fdl:definitions` in the source `datapackage.json`:

```json
{
  "fdl:dependencies": {
    "places": {
      "url": "https://data.example.org/places/",
      "version": "^2.0.0"
    }
  },
  "fdl:definitions": {
    "acme": {
      "url": "https://data.example.org/acme/",
      "version": "^1.0.0"
    }
  }
}
```

- Keys are local identifiers matching `[a-z_][a-z0-9_]*` and must **not** end with `_version`, `_manifest`, or `_token`. Those suffixes are reserved for the generated environment variables (`FDL_DEP_<NAME>_VERSION`, `FDL_DEP_<NAME>_MANIFEST`, and `FDL_DEP_<NAME>_TOKEN`) so names like `x` and `x_version` cannot collide. Both `dataset.json` and `lock.json` reject these suffixes.
- `url` is the dataset's reader URL (`https://`, `http://`, or `file://`) and must never contain credentials, queries or fragments.
- `version` is a SemVer requirement (such as `^2.0.0`, `~2.1.0`, `=2.0.3`, `>=1.0.0 <2.0.0`, or `*`).
- Because `fdl publish` bumps the major version on breaking schema changes, `^2.0.0` tracks compatible minor and patch updates while preventing unexpected breaking changes.

## Lockfile (`fdl-lock.json`)

`fdl-lock.json` lives at the dataset repository root and is intended to be committed to Git for reproducible builds. It conforms to `https://fdl.queria.io/schemas/v2/lock.json`.

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/lock.json",
  "lockfileVersion": 1,
  "dependencies": {
    "places": {
      "url": "https://data.example.org/places/",
      "requested": "^2.0.0",
      "id": "0199a000-0000-7000-8000-000000000001",
      "version": "2.1.3",
      "commit": "019b57a1-0000-7000-8000-000000000001",
      "path": "datapackage-019b57a1-0000-7000-8000-000000000001.json",
      "hash": "sha256:...",
      "catalog": "https://data.example.org/places/rest/019b57a1-0000-7000-8000-000000000001"
    }
  },
  "definitions": {
    "acme": {
      "url": "https://data.example.org/acme/",
      "requested": "^1.0.0",
      "id": "0198a000-0000-7000-8000-000000000001",
      "version": "1.0.0",
      "commit": "019a0000-0000-7000-8000-000000000001",
      "path": "datapackage-019a0000-0000-7000-8000-000000000001.json",
      "hash": "sha256:...",
      "entities": ["acme.customer"]
    }
  }
}
```

- `catalog` is **optional** so datasets without Iceberg metadata (Data Package–only hosts) can still be locked and consumed via `path`.
- `definitions.<name>.entities` caches the entity names (and `former_names`) defined by that version so `fdl check` runs offline.
- Resolution skips versions marked `fdl:expired` or `fdl:withdrawn` and picks the highest remaining version matching `requested`.

## Commands

Dependency resolution, update and build execution are separate operations:

| Command | Behavior |
| --- | --- |
| `fdl dep add <name> <url> [--version <req>] [--definitions]` | Adds or updates a declaration in `datapackage.json` and resolves it into `fdl-lock.json` |
| `fdl dep remove <name> [--definitions]` | Removes a declaration from `datapackage.json` and `fdl-lock.json` |
| `fdl dep list` | Lists declared dependencies and their locked versions |
| `fdl lock [--verify]` | Resolves only unlocked or changed declarations into `fdl-lock.json`, keeping existing locked entries untouched. `--verify` checks locked hashes and availability online |
| `fdl update [name...]` | Re-resolves named (or all) declarations to the highest version matching their SemVer ranges and updates `fdl-lock.json` |
| `fdl env` | Reads `fdl-lock.json` offline and prints environment variables for build tools (such as `$GITHUB_ENV`) |
| `fdl run -- <command...>` | Reads `fdl-lock.json` offline, injects the dependency environment variables, and executes `<command...>` |

## Build environment variables

For each dependency `<name>` (uppercased as `<NAME>`), `fdl env` and `fdl run` expose:

| Variable | Value |
| --- | --- |
| `FDL_DEP_<NAME>` | Pinned Iceberg REST catalog endpoint (`https://…/rest/<commit>`), omitted if `catalog` is absent |
| `FDL_DEP_<NAME>_MANIFEST` | Full URL of the pinned commit manifest (`https://…/datapackage-<commit>.json`) |
| `FDL_DEP_<NAME>_VERSION` | Exact locked SemVer version (e.g., `2.1.3`) |

Builds read data directly over HTTP using these pinned endpoints; FDL does not maintain a local data cache.

## Commit integrity and CI workflows

- `fdl commit` verifies that `fdl-lock.json` matches every entry in `datapackage.json` (same URLs, locked version satisfies `version`, no missing or stale lock entries) and copies the resolved versions into `fdl:dependencies` and `fdl:definitions` of the commit manifest using the same `version` and `commit` keys as `fdl-lock.json` (not `fdl:version` or `fdl:commit`):

```json
{
  "fdl:dependencies": [
    {
      "name": "places",
      "url": "https://data.example.org/places/",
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

`fdl dep add [ALIAS] OWNER/DATASET[@REQ]` resolves a name to a dataset root URL and locks it like a direct URL. A registry is a base URL serving multiple datasets. It needs no additional index file or notification API.

```sh
export FDL_REGISTRY=https://data.example.org/packages/
fdl log --from city/calendar
fdl url --from city/calendar 1.0.0 --sql
fdl dep add city/calendar@1.0.0
fdl dep add holidays city/calendar@^1 --registry https://other.example.org/
```

- An explicit `--registry` overrides `FDL_REGISTRY`. When neither is set, names go to Queria (`https://data.queria.io/datasets/`). Set a private base before resolving private names. Lookup errors never trigger a retry on another registry. Use HTTP(S) or a local file URL without credentials, query or fragment.
- The first name resolves to `https://data.example.org/packages/city/calendar/`. Both parts start with a letter, digit or underscore and continue with letters, digits, underscores, hyphens or dots. Names are ASCII and case sensitive. Publishers serve a regular dataset at that URL.
- DATASET supplies the local dependency name unless an alias is given. Use an explicit alias if DATASET is not a valid dependency name. Remove an existing alias before binding it by name to a different URL or dataset ID.
- A dependency suffix `@1.0.0` means exact, `@^1` means compatible. Omitting the suffix or using `@latest` records a caret range based on the latest active release. Do not combine a suffix with `--version`, which retains its SemVer range semantics.
- Names also work with `--from` on `log`, `url`, `diff` and `export`, and as the URL of `mirror`. Use the existing version arguments of these commands.
- Declarations and locks store resolved URLs. Changing the environment does not redirect updates. Direct URLs ignore the environment and reject an explicit `--registry`. No other registry is tried on failure. Authentication follows the same rules as for a direct URL. Configure only trusted bases.
