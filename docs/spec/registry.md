---
title: Registry protocol
---

Static hosts and queria.io share one read protocol. Fetch `GET /datapackage.json` from the registry’s HTTPS origin, then open the selected release’s `datapackage.json`. See [HTTP and JSON examples](/reference/registry-api).

## Registry listing

Follow the [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/). Use UTF-8 JSON with unique keys. Set `$schema` to `https://datapackage.org/profiles/2.0/datapackage.json` and `profile` to `data-package-catalog`. Each entry in `resources` identifies a single release.

| Field | Requirement |
| --- | --- |
| `name` | Unique resource alias within the listing. Never use it for dataset lookup. |
| `profile`, `format` | `data-package`, `json` |
| `path` | Immutable [release descriptor](/spec/) location relative to the listing or an absolute HTTPS URL |
| `hash` | SHA-256 of the descriptor bytes, encoded as `sha256:` followed by 64 lowercase hexadecimal digits |
| `fdl:handle` | Publisher handle without `@`, matching `^[a-z0-9_][a-z0-9_-]*$` |
| `fdl:publisher` | Registry origin followed by `/publishers/` and a permanent ID matching `^[A-Za-z0-9_-]+$`. Never reassign an ID. |
| `fdl:name`, `fdl:version` | [Dataset name and version](/reference/project) matching the release descriptor |
| `fdl:default` | Optional boolean. At most one active default per publisher and dataset. |
| `fdl:withdrawn` | Optional boolean. On withdrawal set to `true` and retain the original identity, path and hash. |

The `fdl:` fields are FDL extensions. Omitted booleans default to `false`. Generate the listing with its first entry on first publication.

## Version resolution

1. Match the components of `@HANDLE/NAME@VERSION` exactly. Fail on missing, duplicate or withdrawn entries or inconsistent publisher IDs. Never fall back to another release or registry.
2. Resolve `path` and verify the release descriptor digest, name and version. Reject embedded credentials and signed URLs. Never forward registry credentials to another origin.
3. When installing, validate all dependencies before writing the [lockfile](/spec/lock). Store `fdl:publisher` as `publisher`, along with the name, version, resolved URL and hash.

Only unversioned [DuckDB attachments](/integrations/duckdb) use the default. Resolve it once at attach time. Require an explicit version if there is no unique active default.

## Updating the listing

The CLI and deployment job maintain a [static registry](/guides/registry). Hosted services manage their own writes. No common write API is required. Check publishing rights and verify readers can access the descriptor, Iceberg metadata, data files and deletes before switching the listing last. Keep unapproved files out of public storage.

Serialize updates or replace the listing only if its previous state still matches. Accept identical retries. Reject conflicting writes and reuse of withdrawn versions.

## Harvesting between registries

Harvest only public listings from administrator-approved FDL registries. Each listing includes only the source’s own public releases and their withdrawal records. Exclude private and harvested entries.

Validate registry and data origins including redirects, resolve entries as above and verify table readability before indexing results with their source. Install from the original registry. Remove results only on explicit withdrawal matching the stored identity, path and hash. Omission and network errors do not imply withdrawal.
