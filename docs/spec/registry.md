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

The CLI and DuckDB extension recognize URLs, absolute paths and relative paths starting with `./` or `../` first. The `@` in `./example/coffee_shop@1.0.0/datapackage.json` belongs to the path. Reject leading `@`, empty components and repeated separators in registry identifiers before any network request or write.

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

A catalog may also reference subcatalogs. Use the five shared fields and omit all three identity fields on a subcatalog reference. Reject partial identities. Each subcatalog follows the same rules. Reject cross-origin catalog and version-list links, cycles, repeated references and duplicate handle/name pairs across the tree.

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

Named reads start directly at `GET /HANDLE/NAME/datapackage.json`. Fixed release URLs and locked reads bypass both lists.

Both identifiers in the [Registry API example](/reference/registry-api) use `/example/coffee_shop/datapackage.json`.

| Identifier | Selected entry | Regular `fdl update` |
| --- | --- | --- |
| `example/coffee_shop@1.0.0` | Exact `fdl:version` match for `1.0.0` | Skip |
| `example/coffee_shop` | Active entry with `fdl:default` set to `true` | Resolve the default again from the saved list URL |

Fail if the selection is missing, ambiguous or withdrawn. Never infer the default from version ordering or try another registry. [DuckDB](/integrations/duckdb) resolves the version once at attach time.

1. Resolve the selected `path` against the version list URL. In this example, `versions/1.0.0/datapackage.json` resolves to `/example/coffee_shop/versions/1.0.0/datapackage.json`. An immutable external HTTPS URL is also valid.
2. Reject embedded credentials and signed URLs. Never forward registry credentials to another origin. Verify the descriptor digest, name and version against the entry.
3. On installation, validate all dependencies before writing the [lockfile](/spec/lock). Store `fdl:publisher` as `publisher`, along with the name, version, resolved URL and hash. Only unversioned registry installs record the version list URL under the alias in `tracking`.

## Registry history and visibility

Each registry has an independent FDL repository. A commit records listing state per dataset and immutable references to verified releases. One repository covers the full catalog hierarchy. Exclude dataset development history. Allocate one publisher ID per handle before creating proposals and reuse it across concurrent proposals.

1. Operators decide whether to allow direct updates to remote `main` or require review. The operator restricts writes through the service or storage permissions. To enforce review, the service or CI checks the repository, target branch and proposed commit ID against the approval record before updating the branch. FDL leaves the review process to the operator.
2. Keep proposal branches and staged uploads private, including direct file URLs. Reviewing an external URL leaves access at the original host unchanged. Search, name resolution and harvesting use only the deployed state of `main`.
3. For divergent histories compare each dataset’s listing on both branches with the common ancestor. Accept one-sided changes and identical edits. Stop on conflicting edits to the same dataset. Regenerate JSON from the merged state.
4. Advance `main` only if its observed head still matches. Otherwise repeat integration and policy checks against the new head. Deployment jobs must never overwrite a newer deployment with an older commit.

## Updating the listing

[Publishing workflows](/guides/registry) vary by operator. There is no shared write API.

- Submit to a service with `fdl publish HANDLE/NAME --tag VERSION`. If review is required, the service returns `pending` and the registry commit ID. The deployed catalog stays unchanged.
- For a static registry, adding `--repository DIR` commits to the current branch of the local registry without pushing or deploying. The operator runs `fdl export --registry --output DIR` on the latest `main` into a dedicated empty directory, then deploys separately.
- [queria.io](/integrations/queria) also accepts an existing release’s immutable HTTPS descriptor URL through its web interface. Verify publishing rights and control of the origin. Recheck the descriptor and tables immediately before listing. Record the external URL in `path` and the descriptor digest in `hash`. The origin retains the data without a registry copy.

Check publishing rights and reader access to the descriptor, Iceberg metadata, data files and deletes. Accept only identical retries and reject reuse of withdrawn versions.

On additions, withdrawals and default changes, propagate hashes from releases through version lists and parent catalogs to the root last. Serialize deployments per registry. Switch only if the latest `main` commit ID and deployment generation both still match immediately before activation. On conflict, keep the previous deployment live and restart from the latest state.

## Harvesting between registries

Harvest only approved public sources. Exclude private and harvested entries from public catalogs. Retain the catalog reference and withdrawal records even after all versions are withdrawn.

1. Serialize syncs per source and fetch the root every time. Traverse the entire tree on first sync. On later syncs compare against the last successful state for that origin. Reuse a verified subtree only for the same entry under the same parent when the resolved URL, entry kind, identity and hash match and the verified records are still available.
2. Fetch new and changed entries and verify their hashes. Check origins including redirects, match identities across lists and verify release readability. Reject changes to known releases. Index with attribution and install from the original registry.
3. Apply default changes and withdrawals even when reusing files. Honor only explicit withdrawals matching the stored identity, path and digest. Omission does not imply withdrawal.
4. Commit search results and sync state together after validation. On network or hash failures retain the previous state and retry from the root. Hide results from sources whose approval is revoked.
