---
title: Datasets
---

A dataset groups related tables and their descriptions under one name. In [Getting Started](/getting-started), installing `coffee_shop` gives you four tables for customers, products, orders and sales. Each row in `main.sales` represents one product.

Each project manages one dataset. When you publish a release to a [registry](/concepts/registries), it appears in that registry’s [catalog](/concepts/catalogs).

## Which datapackage.json do I edit?

Edit only the [project file](/reference/project) at the project root. FDL uses [Data Package 2.0](https://datapackage.org/standard/data-package/) to describe the dataset at each stage.

| Stage | What the file describes | `version` |
| --- | --- | --- |
| Project | `datapackage.json` lists the input files and columns. | Omit it |
| Build | `dist/datapackage.json` points to the Iceberg tables in the latest local commit. | Absent |
| Release | The distributed `datapackage.json` points to the tables in the tagged commit. | Tag name |

[`fdl build`](/concepts/storage) saves a local commit. [`fdl tag 1.0.0`](/concepts/versioning) names that commit. FDL writes `"version": "1.0.0"` to the release descriptor when you run `fdl publish` or `fdl export --site` with that tag.

## The same table before and after publishing

Each entry in `resources` describes a table ([Data Resource](https://datapackage.org/standard/data-resource/)). Its `schema.fields` lists the columns and their types ([Table Schema](https://datapackage.org/standard/table-schema/)). Both examples show only `main.sales` out of the four tables.

### Project file

In [Create a dataset](/guides/create), `data/sales.csv` already contains the totals for each product. Set `path` relative to the project file.

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "coffee_shop",
  "title": "Coffee Shop",
  "resources": [
    {
      "name": "main.sales",
      "type": "table",
      "format": "csv",
      "path": "data/sales.csv",
      "schema": {
        "fields": [
          {"name": "product", "type": "string"},
          {"name": "units", "type": "integer"},
          {"name": "revenue", "type": "integer"}
        ]
      }
    }
  ]
}
```

### Release file

In the [sample release](/examples/coffee_shop/1.0.0/datapackage.json), the table name and columns stay the same. The `path` now points to an Iceberg metadata file. Both `hash` and `bytes` refer to that file.

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "coffee_shop",
  "title": "Coffee Shop",
  "version": "1.0.0",
  "resources": [
    {
      "name": "main.sales",
      "type": "table",
      "format": "iceberg",
      "path": "tables/main/sales/metadata/00001.metadata.json",
      "hash": "sha256:595875cf946d049a23deeacbf91694263d15a634d969d291f571dd6531058501",
      "bytes": 1244,
      "schema": {
        "fields": [
          {"name": "product", "type": "string"},
          {"name": "units", "type": "integer"},
          {"name": "revenue", "type": "integer"}
        ]
      }
    }
  ]
}
```

The [release](/spec/) omits CSV settings such as the [delimiter](https://datapackage.org/standard/table-dialect/) and any `fdl:scripts` commands.

## Table names in SQL

After `fdl install example/coffee_shop`, prefix `main.sales` with the dataset name.

```sql
SELECT * FROM coffee_shop.main.sales
```

If you [install with an alias](/guides/install) such as `--as cafe`, use `cafe.main.sales`. The alias and selected version are recorded in your project’s [datapackage.lock](/spec/lock). The release still calls the table `main.sales`.
