---
title: JSON Schemas for descriptions
description: Choose the JSON Schema for a dataset, schema or table and check the files together.
---

FDL checks descriptions against three bundled JSON Schemas (Draft 2020-12). The links below open the definitions. Each definition lists the allowed properties under `properties` and the required ones under `required`.

| Description | File | Required property |
| --- | --- | --- |
| [Dataset](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/dataset/v1.json) | Source `datapackage.json` | `name` |
| [Schema](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/schema/v1.json) | `*.fdl.yml` or the front matter of `*.fdl.md` | `schema` |
| [Table](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/table/v1.json) | `*.fdl.yml` or the front matter of `*.fdl.md` | `table` |

The optional `$schema` property identifies the definition. FDL checks the files locally even when you omit it. For an editor that reads local schemas, keep the three directories together. The schema and table definitions refer to `../dataset/v1.json` for shared types such as multilingual text.

## Check a set of files

Start in an empty directory with [FDL installed](/getting-started#install).

```sh
fdl init --name shop
printf 'store,amount\nUeno,800\n' > sales.csv
fdl add sales.csv
```

The source `datapackage.json` now has these properties among others. Keep the permanent `fdl:id` that commits need and the `resources` that describe the data.

```json
{
  "$schema": "https://fdl.queria.io/schemas/dataset/v1.json",
  "name": "shop"
}
```

Save the schema description as `main.fdl.yml`.

```yaml
$schema: https://fdl.queria.io/schemas/schema/v1.json
schema: main
title: Store records
```

Save the table description as `sales.fdl.yml`. Each item in `columns` names a column in the table.

```yaml
$schema: https://fdl.queria.io/schemas/table/v1.json
table: main.sales
title: Sales
columns:
  - name: amount
    description: Total price including tax
```

```sh
fdl check
fdl preview
```

`fdl check` checks property names and types, then matches descriptions to schemas, tables and columns. If a property is unknown, check the file and property path in the error. If a column is unknown, compare its name with the fields in `datapackage.json`. In the preview, `main.sales` has two columns and one described column.
