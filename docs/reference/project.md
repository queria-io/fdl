---
title: datapackage.json
---

Dataset projects define tables. Separate [catalog projects](#catalog-definition) list releases. Both use `datapackage.json` at the project root.

Edit the [project descriptor](/concepts/datasets) here. FDL uses Data Package 2.0 fields for data and metadata. It reserves the `fdl:` prefix for [extensions](https://datapackage.org/standard/glossary/) such as build instructions. No separate `fdl.yml` is needed.

The project root contains `datapackage.json`. You can [write it by hand or generate it](/guides/metadata). The following example is the result of adding the CSV in [Build a table from CSV](/guides/csv).

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "places",
  "resources": [
    {
      "name": "main.places",
      "type": "table",
      "path": "data/places.csv",
      "format": "csv",
      "schema": {
        "fields": [
          {"name": "postal_code", "type": "string"},
          {"name": "town", "type": "string"}
        ]
      }
    }
  ]
}
```

Keep `datapackage.json` and any `datapackage.lock` in version control. The lock records exact dependency selections. Exclude `.fdl/` and generated output in `dist/` and `site/`.

## How Table Schema fits in

Read the example from the outside in.

- [Data Package](https://datapackage.org/standard/data-package/) describes the whole dataset, including its name and list of resources.
- Each entry in `resources` is a [Data Resource](https://datapackage.org/standard/data-resource/). Here it identifies the CSV for `main.places`.
- The `schema` object inside that resource is a [Table Schema](https://datapackage.org/standard/table-schema/). It describes one table. Its `fields` array declares `postal_code` as a string so that `0012345` keeps its leading zeros. It can also describe constraints, primary keys and foreign keys.

Table Schema can stand alone. The Data Resource standard allows an inline object or a path or URL to a separate schema. This example uses the inline form. In SQL, `main` is the namespace containing the table.

## Names and versions

Dataset names, dependency aliases, schemas and table components match `^[a-z_][a-z0-9_]*$`. A table has exactly two components.

Omit `version` from the project descriptor. FDL ignores any existing value when distributing the dataset. Use [`fdl tag`](/concepts/versioning) to name a commit. A tag matches `^[A-Za-z0-9][A-Za-z0-9._-]*$`. Labels compare exactly, so `1.0` and `1.0.0` differ.

## Tables

Each input CSV occupies one entry in `resources`. Resolve `path` relative to this file. For CSV inputs, set `format` to `csv` and list each column in `schema.fields` in header order. The UTF-8 header must have unique names.

Use the standard [Table Dialect](https://datapackage.org/standard/table-dialect/) field `dialect` for CSV parsing options such as `delimiter`. These options apply only to the source CSV.

| Type | Value |
| --- | --- |
| `string` | UTF-8 text including whitespace and leading zeros |
| `integer` | Signed 64-bit integer |
| `number` | 64-bit floating point |
| `boolean` | True or false |

An unquoted empty field is null. A quoted empty field is an empty string. Conversion errors identify the file, row and column. Correct the value or change its declared type before rebuilding.

## SQL models

In the [sample project](/getting-started), `resources` lists three input tables. The SQL file is a recipe for a fourth table. Declare it in `fdl:build` under `models`, keyed by the output table name. Each model supplies a project-relative SQL path and a Table Schema for its result. Reject duplicate names across inputs and outputs.

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "coffee_shop",
  "resources": [
    {
      "name": "main.customers", "type": "table", "format": "csv",
      "path": "data/customers.csv",
      "schema": {"fields": [
        {"name": "customer_id", "type": "integer"},
        {"name": "name", "type": "string"}
      ]}
    },
    {
      "name": "main.products", "type": "table", "format": "csv",
      "path": "data/products.csv",
      "schema": {"fields": [
        {"name": "product_id", "type": "integer"},
        {"name": "product", "type": "string"},
        {"name": "price", "type": "integer"}
      ]}
    },
    {
      "name": "main.orders", "type": "table", "format": "csv",
      "path": "data/orders.csv",
      "schema": {"fields": [
        {"name": "order_id", "type": "integer"},
        {"name": "customer_id", "type": "integer"},
        {"name": "product_id", "type": "integer"},
        {"name": "quantity", "type": "integer"}
      ]}
    }
  ],
  "fdl:build": {
    "models": {
      "main.sales": {
        "path": "models/sales.sql",
        "schema": {"fields": [
          {"name": "product", "type": "string"},
          {"name": "units", "type": "integer"},
          {"name": "revenue", "type": "integer"}
        ]}
      }
    }
  }
}
```

`data/customers.csv`

```csv
customer_id,name
1,Alex
2,Sam
```

`data/products.csv`

```csv
product_id,product,price
1,Latte,5
2,Espresso,3
```

`data/orders.csv`

```csv
order_id,customer_id,product_id,quantity
1,1,1,2
2,2,2,4
3,2,1,1
```

`models/sales.sql`

```sql
SELECT p.product, SUM(o.quantity) AS units,
       SUM(o.quantity * p.price) AS revenue
FROM main.orders AS o
JOIN main.products AS p ON p.product_id = o.product_id
GROUP BY p.product
```

During the build, FDL runs one read-only query per SQL file against the project’s CSV tables. It checks the result against the declared schema and includes the resulting table in the release. Readers need neither the SQL source nor dbt.

After a local build, the sales entry is one of four resources in `dist/datapackage.json`. The example digest is a placeholder. Compute it from the referenced metadata file.

```json
{
  "name": "main.sales",
  "type": "table",
  "format": "iceberg",
  "path": "tables/main/sales/metadata/00001.metadata.json",
  "schema": {"fields": [
    {"name": "product", "type": "string"},
    {"name": "units", "type": "integer"},
    {"name": "revenue", "type": "integer"}
  ]},
  "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
}
```

## Dependencies to share

To share an installed registry dependency, declare its SQL alias and exact reference at the project root. For example, add the following property alongside `resources`.

```json
{
  "fdl:dependencies": {
    "products": "@example/products@1.0.0"
  }
}
```

This is a fragment. During the build, match each entry to its selection in [datapackage.lock](/spec/lock). Fail on a missing or mismatched pin. Emit the resolved identity, immutable HTTPS descriptor URL and hash in the release. Other installed datasets stay local.

## Optional table files

For an input or output table named `SCHEMA.TABLE`, use at most one of these paths relative to the project root.

- `SCHEMA/TABLE.fdl.yml` contains a YAML mapping.
- `SCHEMA/TABLE.fdl.md` uses the same mapping as YAML front matter. The remaining Markdown is the guide at `docs/SCHEMA/TABLE.md` in the release.

The mapping names the table with `name: TABLE`. Its optional `title` and `description` apply to the resource. Each entry in `columns` names an existing field and supplies its optional `title` and `description`. Match by name and preserve the field order and types in `schema.fields`.

Fail the build on unknown tables or fields, mismatched names, duplicate keys or column entries, both file variants for one table, or a guide path collision. Equal declarations in JSON and YAML are accepted. Conflicting values fail with both source paths and the field name. These files are FDL authoring inputs. The release stores the merged descriptions in standard Data Package fields.

## Build output

`fdl build` runs `run`, `test` and `commit` in sequence. The local `dist/datapackage.json` omits `version` and keeps the dataset name, descriptions, table names and field definitions. Each resource now points to a fixed Iceberg metadata file and records its digest.

`fdl tag 1.0.0` names the commit. Selecting that tag with `fdl publish` or `fdl export --site` writes `"version": "1.0.0"` into the [release descriptor](/spec/).

## Catalog definition

`fdl init city-catalog --catalog` creates a draft. Each `fdl add URL` records the release URL and the SHA-256 of the retrieved file in `resources`. The digest below is a placeholder.

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "profile": "data-package-catalog",
  "name": "city-catalog",
  "title": "City data",
  "resources": [
    {
      "name": "population-1",
      "profile": "data-package",
      "format": "json",
      "path": "https://data.example.org/population/versions/1.1.0/datapackage.json",
      "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
    }
  ]
}
```

- `$schema` selects [Data Package 2.0](https://datapackage.org/standard/data-package/). The initial `resources: []` is a draft. FDL sets `$schema` when you add the first release. A build requires at least one entry.
- Following the [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/), set `profile` to `data-package-catalog` at the root and `data-package` on each reference. FDL validates this combination separately.
- `path` is the immutable HTTPS URL of a release’s `datapackage.json`. The `hash` covers that entire file. A mismatch fails the build.
- Each resource `name` is a unique local alias. If `population-1` and `population-2` refer to distinct versions of `population`, the [DCAT 3 listing](/spec/catalog) groups them under that dataset. Conflicting URLs or digests for the same dataset name and version fail validation.

To delist a release, remove its entry and rebuild. The hosted files and registry entry remain available.
