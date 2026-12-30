---
title: JSON Schemas for descriptions
description: Choose the v2 JSON Schema for a dataset, schema, table, manifest, catalog, or lockfile and check the files together.
---

FDL validates source descriptions, published manifests, version lists, and lockfiles against bundled JSON Schemas (Draft 2020-12) under `/schemas/v2/`.

| Document | Schema URL | File | Required property |
| --- | --- | --- | --- |
| [Dataset](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/v2/dataset.json) | `https://fdl.queria.io/schemas/v2/dataset.json` | Source `datapackage.json` | `name` |
| [Schema](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/v2/schema.json) | `https://fdl.queria.io/schemas/v2/schema.json` | `*.fdl.yml` or front matter of `*.fdl.md` | `schema` |
| [Table](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/v2/table.json) | `https://fdl.queria.io/schemas/v2/table.json` | `*.fdl.yml` or front matter of `*.fdl.md` | `table` (`<schema>.<table>`) |
| [Commit manifest](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/v2/manifest.json) | `https://fdl.queria.io/schemas/v2/manifest.json` | Published `datapackage-<commit>.json` | `name`, `resources` |
| [Version list](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/v2/catalog.json) | `https://fdl.queria.io/schemas/v2/catalog.json` | Published `datapackage.json` | `profile`, `resources` |
| [Lockfile](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/v2/lock.json) | `https://fdl.queria.io/schemas/v2/lock.json` | `fdl-lock.json` | `lockfileVersion` |

The optional `$schema` property identifies the definition for editors. FDL checks files against the bundled schemas locally even when you omit `$schema`. See [Metadata and export](/spec/metadata) for how source properties normalize into Data Package 2.0 on commit and export.

In source files, use `id` (UUID) for the permanent dataset identifier and `keywords` for tags. Earlier source aliases (`fdl:id` and `topics`) are also accepted during transition, but specifying both the new and old name in the same object is an error.

## Check a set of files

Start in an empty directory with [FDL installed](/getting-started#install).

```sh
fdl init --name shop
printf 'store,amount\nUeno,800\n' > sales.csv
fdl table add sales.csv
```

The source `datapackage.json` now has these properties among others. Keep the permanent `id` that commits need and the `resources` that describe the data.

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/dataset.json",
  "id": "019a3c4e-0000-7000-8000-000000000001",
  "name": "shop",
  "keywords": ["retail"]
}
```

Save the schema description as `main.fdl.yml`:

```yaml
$schema: https://fdl.queria.io/schemas/v2/schema.json
schema: main
title: Store records
```

Save the table description as `sales.fdl.yml`. Use the qualified table name `<schema>.<table>` (such as `main.sales`). Each item in `columns` names a column in the table:

```yaml
$schema: https://fdl.queria.io/schemas/v2/table.json
table: main.sales
title: Sales
columns:
  - name: amount
    description: Total price including tax
```

```sh
fdl check
```

`fdl check` checks property names and types, then matches descriptions to schemas, tables, and columns and prints the resolved table summary. If a property is unknown, check the file and property path in the error. If a column is unknown, compare its name with the fields in `datapackage.json`. In the output, `main.sales` has two columns and one described column.
