---
title: Registry protocol
---

Static registries and queria.io share one [HTTPS read protocol](/reference/registry-api). Named installs start at the requested dataset’s version list.

| Path | Purpose |
| --- | --- |
| `/datapackage.json` | Dataset catalog for browsing and harvesting only |
| `/HANDLE/NAME/datapackage.json` | Versions of one dataset |
| `/HANDLE/NAME/versions/VERSION/datapackage.json` | Example location of a [release descriptor](/spec/) listing its tables |

## Dataset identifiers

Within a registry, `handle/dataset` combines the publisher handle and dataset name with a slash. Append `@version` only to select a specific release.

For example, `example/coffee_shop@1.0.0` selects the entry with `fdl:handle` set to `example`, `fdl:name` to `coffee_shop` and `fdl:version` to `1.0.0`. The `@` separator is not part of these fields or the version list URL.

## Shared listing fields

Both lists follow the [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/). Set `$schema` to `https://datapackage.org/profiles/2.0/datapackage.json` and `profile` to `data-package-catalog`. Use UTF-8 JSON with unique keys. Each item in `resources` includes these fields.

| Field | Requirement |
| --- | --- |
| `name` | Unique resource alias within the listing. Never use it for lookup. |
| `profile`, `format` | `data-package`, `json` |
| `path` | Target URL. Resolve relative paths against the containing document’s URL. |
| `hash` | SHA-256 of the referenced JSON file, encoded as `sha256:` followed by 64 lowercase hexadecimal digits |

Use the [Data Resource `hash` field](https://datapackage.org/standard/data-resource/). Hash the original bytes after HTTP decompression and before parsing, including whitespace and any trailing newline.

Dataset and release entries also require all three FDL extension fields below.

| Field | Requirement |
| --- | --- |
| `fdl:handle` | Publisher handle, matching `^[a-z0-9_][a-z0-9_-]*$` |
| `fdl:publisher` | Registry origin followed by `/publishers/` and a permanent ID matching `^[A-Za-z0-9_-]+$`. Never reassign an ID. |
| `fdl:name` | [Dataset name](/reference/project) |

## Dataset catalog

By default, list datasets directly in the root. Each `path` resolves to `/HANDLE/NAME/datapackage.json` on the same origin. Its `hash` covers that version list. Keep individual versions out of the root.

A catalog may also reference subcatalogs. Use the five shared fields and omit all three identity fields on a subcatalog reference. Each subcatalog follows the same rules. Reject cross-origin catalog and version-list links, cycles, repeated references and duplicate handle/name pairs across the tree.

## Version list

All entries must share the same publisher identity and match `HANDLE` and `NAME` in the URL. Include these additional fields for each release.

| Field | Requirement |
| --- | --- |
| `fdl:version` | Unique [version label](/reference/project) within this dataset |
| `path` | Immutable relative path or HTTPS URL of the release descriptor |
| `fdl:default` | Optional boolean. At most one active default per publisher and dataset. |
| `fdl:withdrawn` | Optional boolean. On withdrawal set to `true` and retain the original identity, path and hash. |

Omitted booleans default to `false`. Generate the listing with its first entry on first publication.

## Version resolution

Fetch `GET /HANDLE/NAME/datapackage.json` directly without requesting the root. A fixed release URL or existing lock bypasses both lists.

1. Match the components of `HANDLE/NAME@VERSION` exactly. Fail on missing, duplicate or withdrawn entries or inconsistent publisher IDs. Never fall back to another release or registry.
2. Resolve `path` and verify the release descriptor digest, name and version. Reject embedded credentials and signed URLs. Never forward registry credentials to another origin.
3. When installing, validate all dependencies before writing the [lockfile](/spec/lock). Store `fdl:publisher` as `publisher`, along with the name, version, resolved URL and hash.

For unversioned installs and [eligible updates](/reference/cli#fdl-update), select the single active entry with `fdl:default` set to `true` and apply the same checks. Fail if there is no unique active default. Unversioned [DuckDB attachments](/integrations/duckdb) resolve the default once at attach time.

## Registry history and visibility

Each registry has an independent FDL repository. A commit records listing state per dataset and immutable references to verified releases. One repository covers the full catalog hierarchy. Exclude dataset development history.

1. Operators decide whether to allow direct updates to remote `main` or require review. The operator restricts writes through the service or storage permissions. To enforce review, the service or CI verifies the approved commit ID before updating the branch. FDL leaves the review process to the operator.
2. Keep pending branches and all staged files private, including direct file URLs. Search, name resolution and harvesting use only the deployed state of `main`.
3. For divergent histories compare each dataset’s listing on both branches with the common ancestor. Accept one-sided changes and identical edits. Stop on conflicting edits to the same dataset. Regenerate JSON from the merged state.
4. Advance `main` only if its observed head still matches. Otherwise repeat integration and policy checks against the new head. Deployment jobs must never overwrite a newer deployment with an older commit.

## Updating the listing

The CLI and deployment job maintain a [static registry](/guides/registry). Hosted services manage their own writes. No common write API is required. Check publishing rights and verify readers can access the descriptor, Iceberg metadata, data files and deletes before switching the version list. On additions, withdrawals and default changes, record the new list hash in its parent. Propagate hashes from child to parent and replace the root last. Keep unapproved files out of public storage.

Serialize updates or replace the listing only if its previous state still matches. Accept identical retries. Reject conflicting writes and reuse of withdrawn versions.

## Harvesting between registries

Harvest only approved public sources. Exclude private and harvested entries from public catalogs. Retain the catalog reference and withdrawal records even after all versions are withdrawn.

1. Traverse the full tree on first sync. On later syncs compare against the last successful state for that origin. Reuse a verified subtree only when the resolved URL, entry kind, identity and hash match and the verified records are still available.
2. Fetch new and changed entries and verify their hashes. Check origins including redirects, match identities across lists and verify release readability. Index with attribution and install from the original registry.
3. Honor only explicit withdrawals matching the stored identity, path and digest. Omission does not imply withdrawal.
4. Commit search results and sync state together after validation. On network or hash failures retain the previous state and retry from the root.
