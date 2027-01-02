---
title: Registry protocol
description: Resolve package names using a static base URL and look up immutable release URLs.
---

## Static registry resolution

`fdl install OWNER/DATASET[@REQ] [--name ALIAS]` resolves a name to a dataset root URL and locks it like a direct URL. A registry is a base URL serving multiple datasets. It needs no additional index file or notification API.

```sh
export FDL_REGISTRY=https://data.example.org/packages/
fdl log --from city/calendar
fdl url --from city/calendar 1.0.0
fdl install city/calendar@1.0.0
fdl install city/calendar@^1.0.0 --name holidays --registry https://other.example.org/
```

- An explicit `--registry` overrides `FDL_REGISTRY`. When neither is set, names go to Queria (`https://data.queria.io/datasets/`). Set a private base before resolving private names. Lookup errors never trigger a retry on another registry. Use HTTP(S) or a local file URL without credentials, query or fragment.
- The first name resolves to `https://data.example.org/packages/city/calendar/`. Both parts start with a letter, digit or underscore and continue with letters, digits, underscores, hyphens or dots. Names are ASCII and case sensitive. Publishers serve a regular dataset at that URL.
- DATASET supplies the local dependency name unless an alias is given. Use an explicit alias if DATASET is not a valid dependency name. Remove an existing alias before binding it by name to a different URL or dataset ID.
- A dependency suffix `@1.0.0` means exact, `@^1.0.0` means compatible. Reinstalling without a suffix preserves the declaration and pin. Omitting the suffix on first install or explicitly using `@latest` records a caret range based on the latest active stable release. A full version such as `--version 1.0.0` is also exact. Do not combine it with a suffix.
- Names also work with `--from` on `log`, `url`, `diff` and `export`, and as the URL of `mirror`. Use the existing version arguments of these commands.
- All registries use the same object with url and version. Names are accepted only as CLI arguments. Locks always contain the resolved URL. Changing the environment does not redirect updates. Direct URLs ignore the environment and reject an explicit `--registry`. No other registry is tried on failure. Authentication follows the same rules as for a direct URL. Configure only trusted bases.

The CLI expands `@^1` to `^1.0.0`. See [lockfiles](/spec/dependencies) for stored forms.

## Reading a release

1. Read `datapackage.json` relative to the package root.
2. Select an active release matching the request. Verify the descriptor at the listed path against its hash, package ID, name and commit.
3. For tables, use the commit-specific `rest/<commit>/` endpoint. Resolve file paths from the package root. See the [host layout](/spec/layout) for the full protocol.

## Version paths on a gateway

A gateway in front of a host may accept a version as one path segment that starts with `@`. Static hosts do not need this: readers resolve the version from `datapackage.json` and use the commit paths.

| Path under the dataset URL | Served from |
| --- | --- |
| `@1.2.0/datapackage.json` | The manifest at the `path` of the version list entry, normally `datapackage-<commit>.json` |
| `@1.2.0/iceberg/…` | `rest/<commit>/…` |
| `@1.2.0/` and a relative path from the manifest, such as `tables/…`, `assets/…`, `profiles/…` or `commits/<commit>.db` | The same path without the version segment |

- The segment is `@` and a complete version number, `@` and a major version such as `@1` for the newest 1.x release, or `@latest`. The gateway finds the commit in the version list and ignores withdrawn and expired versions. Files are not copied for each version.
- For a moving selector, keep table reads on the commit chosen when the client connects. A client can use the immutable `rest/<commit>/` URL directly.
- Below `@1` and `@latest`, responses for `datapackage.json` and for `iceberg/…` paths without a commit can change with each publication and need a short cache (for example `max-age=60`).
- A first path segment that starts with `@` is reserved for versions. Nothing under a host root uses such a name.
- Package names keep the version after the name, as in `owner/name@1.2.0`. The URL of the same version is `<dataset URL>/@1.2.0/`.
