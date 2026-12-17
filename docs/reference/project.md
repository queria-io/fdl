---
title: datapackage.json
---

The project root contains `datapackage.json`. You can [write it by hand or generate it](/guides/metadata). The following example is the result of adding the CSV in [Build a table from CSV](/guides/csv).

```json
{
  "name": "places",
  "version": "1.0.0",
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

- [Data Package](https://datapackage.org/standard/data-package/) describes the whole dataset, including its name, version and list of resources.
- Each entry in `resources` is a [Data Resource](https://datapackage.org/standard/data-resource/). Here it identifies the CSV for `main.places`.
- The `schema` object inside that resource is a [Table Schema](https://datapackage.org/standard/table-schema/). It describes one table. Its `fields` array declares `postal_code` as a string so that `0012345` keeps its leading zeros. It can also describe constraints, primary keys and foreign keys.

Table Schema can stand alone. The Data Resource standard allows an inline object or a path or URL to a separate schema. This example uses the inline form. In SQL, `main` is the namespace containing the table.

## Names and versions

Dataset names, dependency aliases, schemas and table components match `^[a-z_][a-z0-9_]*$`. A table has exactly two components. The version matches `^[A-Za-z0-9][A-Za-z0-9._-]*$`. Labels compare exactly, so `1.0` and `1.0.0` differ.

## Tables

Each table occupies one entry in `resources`. Resolve `path` relative to this file. For CSV inputs, set `format` to `csv` and list each column in `schema.fields` in header order. The UTF-8 header must have unique names.

| Type | Value |
| --- | --- |
| `string` | UTF-8 text including whitespace and leading zeros |
| `integer` | Signed 64-bit integer |
| `number` | 64-bit floating point |
| `boolean` | True or false |

An unquoted empty field is null. A quoted empty field is an empty string. Conversion errors identify the file, row and column. Correct the value or change its declared type before rebuilding.

## SQL models

The [sample project](/getting-started) declares `main.sales` with `type: table`, `format: sql` and `path: models/sales.sql`. Its `schema.fields` lists `product` (string), `units` (integer) and `revenue` (integer) in that order.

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

## Optional table files

For a resource named `SCHEMA.TABLE`, use at most one of these paths relative to the project root.

- `SCHEMA/TABLE.fdl.yml` contains a YAML mapping.
- `SCHEMA/TABLE.fdl.md` uses the same mapping as YAML front matter. The remaining Markdown is the guide at `docs/SCHEMA/TABLE.md` in the release.

The mapping names the table with `name: TABLE`. Its optional `title` and `description` apply to the resource. Each entry in `columns` names an existing field and supplies its optional `title` and `description`. Match by name and preserve the field order and types in `schema.fields`.

Fail the build on unknown tables or fields, mismatched names, duplicate keys or column entries, both file variants for one table, or a guide path collision. Equal declarations in JSON and YAML are accepted. Conflicting values fail with both source paths and the field name. These files are FDL authoring inputs. The release stores the merged descriptions in standard Data Package fields.

## Build output

`fdl build` leaves the project definition intact. For a local build it generates [dist/datapackage.json](/spec/) with the same dataset identity, descriptions, table names and field definitions. Each resource now points to a fixed Iceberg metadata file and records its digest. If a tool generates the descriptor, edit its source and regenerate it before rebuilding.
