---
title: Dependencies and lockfile
description: SemVer dataset dependencies in datapackage.json, the Git-tracked fdl-lock.json lockfile, and reproducible build commands.
---

FDL treats datasets as versioned packages. A dataset declares its upstream datasets with SemVer version ranges in `datapackage.json`, pins exact resolved commits and hashes in `fdl-lock.json`, and reads them remotely during builds without copying data files locally.

## Declaring dependencies

When a build needs a specific vocabulary release, pin the package in `dependencies` like any other input. A column can use `rdfType` without a package dependency.

Source and lock files use alias maps. The root `dependencies` array of a release records the pinned inputs.


```json
{
  "dependencies": {
    "places": {"url": "https://data.queria.io/datasets/city/places/", "version": "^2.0.0"},
    "acme": {
      "url": "https://data.example.org/acme/",
      "version": "^1.0.0"
    }
  }
}
```

- Aliases match `[a-z_][a-z0-9_]*`. The CLI derives a default from the package name. For example, `abc-def`, `123` and `new_token` become `abc_def`, `_123` and `new_token_data`. The SDK reserves the suffixes `_version`, `_manifest` and `_token`. Choose an explicit alias on collision.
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
      "requested": {"url": "https://data.queria.io/datasets/city/places/", "version": "^2.0.0"},
      "id": "0199a000-0000-7000-8000-000000000001",
      "version": "2.1.3",
      "commit": "019b57a1-0000-7000-8000-000000000001",
      "hash": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    },
    "acme": {
      "url": "https://data.example.org/acme/",
      "requested": {"url": "https://data.example.org/acme/", "version": "^1.0.0"},
      "id": "0198a000-0000-7000-8000-000000000001",
      "version": "1.0.0",
      "commit": "019a0000-0000-7000-8000-000000000001",
      "hash": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    }
  }
}
```

- Each dependency in lock format 2 contains exactly `requested`, `url`, `id`, `version`, `commit` and `hash`. The original declaration is stored as `requested`. Use separate aliases for different releases of a package.
- `fdl check` validates pins offline. `fdl install --frozen` also verifies remote manifests.
- The CLI reads a 0.55.0 format 1 lock and its matching `fdl:dependencies` declaration in memory. Locks containing `definitions` are unsupported. Plain `fdl install` and `fdl install --frozen` leave the pins and files unchanged. The latter checks the historical `path` against the index entry. Any historical `catalog` must match the fixed REST URL.
- `fdl update NAME` resolves the selected dependency within its declared range and saves format 2. Other pins stay fixed.
- Resolution skips versions marked `fdl:expired` or `fdl:withdrawn` and picks the highest remaining version matching `requested`.
- A known dataset ID and version must keep the same commit and hash across aliases in the current lock. To downgrade, specify an exact release, for example `fdl install city/places@2.0.0 --name places`.
- `fdl update places` leaves other inputs untouched. If other declarations and pins differ, reconcile them first with `fdl install`.
- HTTP(S) hosts reject push and publish of commits with file: inputs. Move inputs to HTTP(S) and make a new commit. For local-only distribution use a file URL with `host add --url`.

See [install and update](/using/install) for the full workflow and the [registry protocol](/spec/registry) for name resolution.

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
      "hash": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    }
  ]
}
```

Build from the committed lock. Run `fdl update` explicitly to refresh pins.
