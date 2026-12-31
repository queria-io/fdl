---
title: Metadata and export
description: JSON Schema URLs, normalization from source descriptions to Data Package 2.0, and standalone metadata export.
---

FDL 0.51 integrates dataset metadata directly into the package workflow and normalizes authored descriptions into standard Data Package 2.0 JSON.

## JSON Schemas

All six FDL JSON Schemas (Draft 2020-12) are published under `https://fdl.queria.io/schemas/v2/`:

| File | `$schema` URL | Unknown properties |
| --- | --- | --- |
| Published version list (`datapackage.json`) | `https://fdl.queria.io/schemas/v2/catalog.json` | Allowed (`true`) |
| Published commit manifest (`datapackage-<commit>.json`) | `https://fdl.queria.io/schemas/v2/manifest.json` | Allowed (`true`) |
| Source `datapackage.json` | `https://fdl.queria.io/schemas/v2/dataset.json` | Rejected (`false`), except namespaced `ns:key` (`ns != fdl`) and `annotations` |
| Source schema file (`*.fdl.yml` / `*.fdl.md`) | `https://fdl.queria.io/schemas/v2/schema.json` | Rejected (`false`), except namespaced `ns:key` (`ns != fdl`) and `annotations` |
| Source table file (`*.fdl.yml` / `*.fdl.md`) | `https://fdl.queria.io/schemas/v2/table.json` | Rejected (`false`), except namespaced `ns:key` (`ns != fdl`) and `annotations` |
| Lockfile (`fdl-lock.json`) | `https://fdl.queria.io/schemas/v2/lock.json` | Allowed (`true`) |

- Source `datapackage.json` also accepts the official Data Package 2.0 `$schema` URL (`https://datapackage.org/profiles/2.0/datapackage.json`).
- Unknown `fdl:*` keys in source files are always errors so typos are caught by `fdl check`.
- Non-breaking additions to schema v2 update the `/schemas/v2/` definitions in place. Only breaking format changes introduce a new major schema path.

## Source-to-manifest normalization

Authors write concise source files (`datapackage.json`, `*.fdl.yml`, `*.fdl.md`, and optionally a dbt `manifest.json`) with shorthand syntax and multilingual text maps. `fdl commit` and `fdl export` normalize them into strict Data Package 2.0 JSON:

| Scope | Source authoring form | Normalized manifest form |
| --- | --- | --- |
| Dataset ID | `id` (UUID; legacy alias `fdl:id` is also accepted, specifying both is an error) | `id` |
| Languages | `language: "en"` + multilingual maps `{ "en": "…", "ja": "…" }` | `languages: ["en", "ja"]` ([Language Support recipe](https://datapackage.org/recipes/language-support/)); `languages[0]` is the default language |
| Multilingual text | `title: { "en": "Shop", "ja": "店舗" }` | `title: "Shop"` (default language string) + `fdl:translations: { "ja": { "title": "店舗" } }` |
| Dataset keywords | `keywords: ["retail"]` or multilingual map (legacy alias `topics` is also accepted, specifying both is an error) | `keywords: ["retail"]` + `fdl:translations.<lang>.keywords` |
| Schema / table / column keywords | `keywords: [...]` (legacy alias `topics` is also accepted, specifying both is an error) | `fdl:keywords: [...]` + `fdl:translations.<lang>.keywords` |
| Licenses | `["CC-BY-4.0"]` or `{ id, url, title, commercial_use, share_alike, attribution_required }` | `licenses: [{ name, path, title, fdl:commercialUse, fdl:shareAlike, fdl:attributionRequired }]` |
| Sources | `[{ id, title, url }]` or `["id"]` | `sources: [{ fdl:id, title, path }]` |
| Contributors | `[{ id, title, url, roles }]` | `contributors: [{ fdl:id, title, path, roles }]` |
| Table name | Always `<schema>.<table>` (e.g., `main.sales`) in source files (`table.json`); omitting `main.` is accepted only in CLI arguments | Always `<schema>.<table>` (e.g., `main.sales`) |
| Keys | `primary_key`, `unique_keys`, `foreign_keys` | `schema.primaryKey`, `schema.uniqueKeys`, `schema.foreignKeys` |
| Column role | `role`, or `dimension: categorical` / `time` in the legacy form | `fdl:role`: `entity`, `time`, `category` or `measure`. `fdl:dimension` is not written |
| Other metadata | `synonyms`, `repository`, `update_frequency`, `temporal_coverage`, `spatial_coverage`, `entities`, `hidden`, `relations`, `metrics`, `entity`, `form`, `granularity`, `unit`, `aggregate`, `asset`, `annotations` | `fdl:synonyms`, `fdl:repository`, `fdl:updateFrequency`, `fdl:temporalCoverage`, `fdl:spatialCoverage`, `fdl:entities`, `fdl:hidden`, `fdl:relations`, `fdl:metrics`, `fdl:entity`, `fdl:form`, `fdl:granularity`, `fdl:unit`, `fdl:aggregate`, `fdl:asset`, `fdl:annotations` |

## Standalone metadata export (`fdl export`)

FDL core produces normalized Data Package 2.0 JSON as its single canonical metadata output. Rendering static HTML catalogs, Markdown documentation, Schema.org JSON-LD, or DCAT feeds is intentionally decoupled into downstream tools that consume this JSON (and associated assets).

```sh
fdl export                         # Validate local project and write normalized JSON to stdout
fdl export -o metadata.json        # Write normalized JSON to a file
fdl export --meta-only             # Validate and export from description files (+ dbt) without data files
fdl export --out-dir dist-meta     # Write a self-contained bundle matching the published host layout
fdl export --from <URL> [VERSION]  # Fetch, hash-verify and output a published commit manifest
fdl export --to <HOST> [VERSION]   # Same as --from, using a configured host in fdl:publish
```

### Modes and guarantees

- **Single-JSON output (stdout or `-o`)**: Emits the normalized Data Package 2.0 JSON. For uncommitted local projects, `fdl:commit` and `created` are omitted, and document resources reference their workspace paths.
- **`--meta-only`**: Allows authoring, checking and exporting metadata before data files or a DuckLake catalog exist. Format validation, duplicate checks, document link checks and cross-table references run as usual; physical Parquet type checks and data-level key checks are skipped.
- **Bundle output (`--out-dir <DIR>`)**: Writes `datapackage.json` (the normalized manifest) together with `assets/<SHA-256>` (guide Markdown bodies stripped of YAML front matter, translations, linked images and attached documents). The directory structure matches a published host, so external static-site or documentation generators can use identical reader code for both local previews and published datasets.
