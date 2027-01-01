---
title: Metadata and catalog authoring
description: Author dataset, schema, table, and column metadata, validate with fdl check, and export normalized Data Package 2.0 catalogs with fdl export.
---

FDL treats documentation and metadata as first-class source files inside the dataset repository. When you commit or export, FDL validates every file against the [v2 JSON Schemas](/reference/descriptions) and normalizes them into a standard [Data Package 2.0](https://datapackage.org/) manifest that any catalog UI or downstream tool can consume.

## Source files

A dataset repository holds three kinds of metadata files:

| File | Scope | Required keys |
| --- | --- | --- |
| `datapackage.json` | Dataset title, description, languages, licenses, sources, contributors, coverage, entities, documents | `name` (`id` is added by `fdl init`) |
| `*.fdl.yml` or `*.fdl.md` (with `schema:`) | Schema title, description, keywords, synonyms, documents | `schema` |
| `*.fdl.yml` or `*.fdl.md` (with `table:`) | Table title, description, keys, columns, metrics, relations, overrides for licenses/sources/coverage | `table` (`<schema>.<table>`) |

Place `*.fdl.yml` and `*.fdl.md` files anywhere in the dataset directory (for example under `docs/`). In `*.fdl.md`, put the YAML metadata in `---` front matter and write the human-readable guide in the Markdown body below it. In `*.fdl.yml`, write YAML only.

## Dataset metadata (`datapackage.json`)

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/dataset.json",
  "id": "019a3c4e-0000-7000-8000-000000000001",
  "name": "city-shop-stats",
  "language": "en",
  "title": {
    "en": "City Shop Statistics",
    "ja": "市区町村別 店舗統計"
  },
  "description": {
    "en": "Monthly retail store counts and sales totals by municipality.",
    "ja": "市区町村ごとの月次店舗数と売上合計。"
  },
  "keywords": ["retail", "statistics"],
  "synonyms": ["shop-stats"],
  "update_frequency": "monthly",
  "licenses": ["CC-BY-4.0"],
  "sources": [
    {
      "id": "example-bureau",
      "title": "Example Statistics Bureau",
      "url": "https://stats.example.org/"
    }
  ],
  "contributors": [
    {
      "id": "alice",
      "title": "Alice",
      "roles": ["publisher", "custodian"]
    }
  ],
  "spatial_coverage": ["JP"],
  "temporal_coverage": { "start": "2020-04", "end": null },
  "entities": [
    {
      "name": "example.store",
      "title": "Store"
    }
  ],
  "resources": []
}
```

Values in `contributors[].roles` follow ISO 19115-1 (`CI_RoleCode`), such as `publisher`, `author`, `custodian`, `originator`, `processor`, `contributor`, or `owner`.

### Multilingual text and guide translations

- Write plain strings in the dataset's default `language`, or write language maps keyed by BCP 47 tag (`{ "en": "…", "ja": "…" }`).
- During `fdl commit` and `fdl export`, FDL puts the default-language text in standard fields (`title`, `description`, `keywords`) and moves other languages into `fdl:translations`, while recording all languages in `languages`.
- To translate `README.md` or a `*.fdl.md` guide body, save a sibling file with the language tag before `.md` (`README.ja.md`, `docs/sales.fdl.ja.md`). Translated `*.fdl.<lang>.md` files contain only the Markdown body without YAML front matter.

### Licenses

FDL ships a built-in registry of 29 common open data and software licenses (including `CC-BY-4.0`, `CC0-1.0`, `Apache-2.0`, `ODbL-1.0`, `JP-PDL-1.0`, and `CC-BY-2.1-JP`) for which rights metadata (`commercial_use`, `share_alike`, `attribution_required`) and canonical URLs are populated automatically when written as a string:

```json
{ "licenses": ["CC-BY-4.0"] }
```

Licenses that are not in the built-in 29-entry list (such as `MIT`) emit only `{"name": "MIT"}` without URL or usage terms when written as a string. For custom terms or any license not in the built-in list whose URL and usage terms you want to state, write an object:

```json
{
  "licenses": [
    {
      "id": "city-open-terms",
      "title": "Example City Open Data Terms",
      "url": "https://example.org/open-data-terms",
      "commercial_use": true,
      "share_alike": false,
      "attribution_required": true
    }
  ]
}
```

You can also declare `licenses` on an individual table file to override the dataset-level license for that table.

## Table, column, key, and metric metadata

A `*.fdl.md` (or `*.fdl.yml`) file describes one table (`<schema>.<table>`), its relational keys, its columns, its analytical metrics, and its entity relations:

```markdown
---
$schema: https://fdl.queria.io/schemas/v2/table.json
table: main.sales
title:
  en: Monthly sales
  ja: 月次売上
description: Monthly sales totals per store and municipality.
keywords: [sales, revenue]
primary_key: [month, store_id]
unique_keys:
  - [invoice_batch_id]
foreign_keys:
  - fields: [store_id]
    reference:
      resource: main.stores
      fields: [store_id]
columns:
  - name: month
    title: Month
    description: First day of the reporting month.
    role: time
    granularity: month
  - name: store_id
    title: Store ID
    entity: example.store
  - name: city_code
    title: Municipality code
    entity: example.city
  - name: amount
    title: Sales amount (JPY)
    description: Total sales including tax.
    role: measure
    unit: JPY
    aggregate: sum
metrics:
  - name: total_sales
    agg: sum
    expr: amount
    description: Total monthly sales in JPY.
relations:
  - subject: store_id
    property: areaServed
    object: city_code
---
Each row aggregates completed transactions for one store in one calendar month.

Cancelled orders are excluded before aggregation.
```

Because `foreign_keys` above references `main.stores(store_id)`, describe `main.stores` with a matching `primary_key` (or `unique_keys`) in `docs/stores.fdl.yml`:

```yaml
$schema: https://fdl.queria.io/schemas/v2/table.json
table: main.stores
title: Stores
primary_key: [store_id]
columns:
  - name: store_id
    title: Store ID
    entity: example.store
  - name: name
    title: Store name
```

### Column roles for catalog UIs and search

- **`role`**: Says what the column is for: `entity`, `time`, `category` or `measure`. A column has one role. You can leave it out where another property tells it, such as `entity`. See [Column roles](/guides/publishing#column-roles).
- **`entity`**: Names what the values identify, such as `example.store`. Columns sharing an `entity` can be joined across tables and datasets. Define your own identifiers under `entities` in `datapackage.json`, and use those of another dataset through [`fdl:definitions`](/guides/upstreams#entity-definitions-from-another-dataset).
- **`granularity`**: Specifies the time resolution of a `time` column (`nanosecond` through `year`).
- **`unit`** and **`aggregate`**: Describe a `measure` column: the unit of its values and how to total them.
- **`asset: true`**: Marks a column whose values are lowercase SHA-256 hashes of attached asset files under `assets/`. See [Geometry and asset columns](/guides/geometry-and-assets).
- **`hidden: true`** (on a table) or **`"fdl:undescribed": "hidden"`** (in `datapackage.json`): Hides helper or staging tables from catalog listings while keeping them queryable.

### Custom extensions (`annotations` and namespaced keys)

Source files reject unknown unnamespaced keys so typos are caught early by `fdl check`. To attach tool-specific metadata, use either `annotations` (keyed by tool name) or a namespaced key `<ns>:<key>` where `<ns>` is not `fdl`:

```yaml
annotations:
  portal:
    featured: true
```

## Validate before publishing (`fdl check`)

Run `fdl check` whenever you edit descriptions or tables:

```sh
fdl check
```

`fdl check` validates:

- JSON Schema conformance for `datapackage.json`, every `*.fdl.yml` / `*.fdl.md`, and `fdl-lock.json`
- Table and column names against imported tables or DuckLake catalog tables
- Primary, unique, and foreign key definitions
- Entity register columns and `relations` references
- Links inside `README.md` and `*.fdl.md` guides and attached documents

Errors fail the command and block `fdl commit` / `fdl publish`. Warnings (such as missing licenses on visible tables) are reported without blocking.

## Standalone metadata export (`fdl export`)

FDL does not embed a fixed HTML catalog generator. Instead, `fdl export` produces normalized Data Package 2.0 JSON (and optional asset bundles) that any static-site generator, documentation pipeline, or data portal can render.

```sh
# Validate local project and print normalized Data Package 2.0 JSON
fdl export

# Save normalized metadata to a file
fdl export -o catalog-manifest.json

# Validate and export descriptions before any data files exist
fdl export --meta-only -o catalog-manifest.json

# Write a self-contained bundle (datapackage.json + assets/<sha256>)
# matching the published host layout for local preview or static site builds
fdl export --out-dir dist-catalog

# Fetch, hash-verify, and export a published version from a remote host
fdl export --from https://data.example.org/shop/ 1.2.0 -o shop-1.2.0.json
```

### Typical decoupled catalog workflow

1. Author `datapackage.json`, `README.md`, and `*.fdl.md` / `*.fdl.yml` in Git (and optionally import model descriptions from dbt via `fdl config dbt target/manifest.json`).
2. Run `fdl check` in pull-request CI — or `fdl export --meta-only` if data files are generated only on scheduled runs.
3. Run `fdl export --out-dir preview/` to build a local catalog preview with your own static-site renderer, or point that same renderer directly at the published HTTPS host (`datapackage.json` → `datapackage-<commit>.json`).

See [Metadata and export specification](/spec/metadata) for the complete source-to-manifest normalization table and [JSON Schemas for descriptions](/reference/descriptions) for schema URLs.
