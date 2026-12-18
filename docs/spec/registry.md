---
title: Registry protocol
---

Static registries and queria.io share one [HTTPS read protocol](/reference/registry-api). Named installs start at the requested dataset’s version list.

| Path | Purpose |
| --- | --- |
| `/datapackage.json` | Dataset catalog for browsing and harvesting only |
| `/HANDLE/NAME/datapackage.json` | Versions of one dataset |
| `/HANDLE/NAME/versions/VERSION/datapackage.json` | Example location of a [release descriptor](/spec/) listing its tables |

## Shared listing fields

Both lists follow the [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/). Set `$schema` to `https://datapackage.org/profiles/2.0/datapackage.json` and `profile` to `data-package-catalog`. Use UTF-8 JSON with unique keys. Each item in `resources` includes these fields.

| Field | Requirement |
| --- | --- |
| `name` | Unique resource alias within the listing. Never use it for lookup. |
| `profile`, `format` | `data-package`, `json` |
| `fdl:handle` | Publisher handle without `@`, matching `^[a-z0-9_][a-z0-9_-]*$` |
| `fdl:publisher` | Registry origin followed by `/publishers/` and a permanent ID matching `^[A-Za-z0-9_-]+$`. Never reassign an ID. |
| `fdl:name` | [Dataset name](/reference/project) |

The `fdl:` fields are FDL extensions. Resolve relative paths against the URL of the containing document.

## Dataset catalog

List each handle and dataset name pair once. Its `path` must resolve to `/HANDLE/NAME/datapackage.json` on the same origin. Omit `hash` and version details because adding or withdrawing a release changes the target.

To split a large catalog, set the top-level `fdl:next` to a same-origin relative path to the next page. Omit it on the last page. Reject loops, duplicate entries across pages and cross-origin navigation.

## Version list

All entries must share the same publisher identity and match `HANDLE` and `NAME` in the URL. Include these additional fields for each release.

| Field | Requirement |
| --- | --- |
| `fdl:version` | Unique [version label](/reference/project) within this dataset |
| `path` | Immutable relative path or HTTPS URL of the release descriptor |
| `hash` | SHA-256 of the descriptor bytes, encoded as `sha256:` followed by 64 lowercase hexadecimal digits |
| `fdl:default` | Optional boolean. At most one active default per publisher and dataset. |
| `fdl:withdrawn` | Optional boolean. On withdrawal set to `true` and retain the original identity, path and hash. |

Omitted booleans default to `false`. Generate the listing with its first entry on first publication.

## Version resolution

Fetch `GET /HANDLE/NAME/datapackage.json` directly without requesting the root. A fixed release URL or existing lock bypasses both lists.

1. Match the components of `@HANDLE/NAME@VERSION` exactly. Fail on missing, duplicate or withdrawn entries or inconsistent publisher IDs. Never fall back to another release or registry.
2. Resolve `path` and verify the release descriptor digest, name and version. Reject embedded credentials and signed URLs. Never forward registry credentials to another origin.
3. When installing, validate all dependencies before writing the [lockfile](/spec/lock). Store `fdl:publisher` as `publisher`, along with the name, version, resolved URL and hash.

Only unversioned [DuckDB attachments](/integrations/duckdb) use the default. Resolve it once at attach time. Require an explicit version if there is no unique active default.

## Updating the listing

The CLI and deployment job maintain a [static registry](/guides/registry). Hosted services manage their own writes. No common write API is required. Check publishing rights and verify readers can access the descriptor, Iceberg metadata, data files and deletes before switching the version list. Add a new dataset to the catalog last. Adding or withdrawing versions leaves the root unchanged. Keep unapproved files out of public storage.

Serialize updates or replace the listing only if its previous state still matches. Accept identical retries. Reject conflicting writes and reuse of withdrawn versions.

## Harvesting between registries

Harvest only public listings from administrator-approved FDL registries. Traverse all pages and match each dataset’s publisher ID against its version list. Recheck those lists even if the root is unchanged. Retain the catalog reference after all versions are withdrawn. Exclude private and harvested entries.

Validate registry and data origins including redirects, resolve entries as above and verify table readability before indexing results with their source. Install from the original registry. Remove results only on explicit withdrawal matching the stored identity, path and hash. Omission and network errors do not imply withdrawal.
