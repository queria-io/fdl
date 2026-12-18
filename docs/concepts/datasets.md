---
title: Datasets
---

Each dataset project manages one dataset. A [data catalog](/concepts/catalogs) lists releases from multiple projects.

A dataset groups related tables and their descriptions under one name. For example, `coffee_shop` contains customers, products, orders and sales. Install the dataset once to query all four tables with SQL.

A commit records a dataset under a unique ID. A [tag](/concepts/versioning) gives that commit a name such as `1.0.0`.

## Data Package and datapackage.json

[Data Package 2.0](https://datapackage.org/standard/data-package/) defines how to describe a dataset. FDL uses this standard to record the dataset name and list of tables in `datapackage.json`.

For example, the release descriptor for `coffee_shop` tells you where to find the sales table, `main.sales`, and which columns it contains.

- [Data Resource](https://datapackage.org/standard/data-resource/) describes one entry in `resources`. In the release descriptor, find the entry named `main.sales` and follow its `path` to the Iceberg metadata for that table.
- [Table Schema](https://datapackage.org/standard/table-schema/) describes columns and constraints. The `schema.fields` array lists the names and types of `product`, `units`, and `revenue`.

The [project descriptor](/reference/project) uses the same standard. For CSV input, [Table Dialect](https://datapackage.org/standard/table-dialect/) describes settings such as the delimiter. Readers of the built table need no CSV settings.

## Which datapackage.json do I edit?

Edit the file at the project root. `fdl build` reads it and generates a descriptor for the completed tables. You only maintain one definition.

| | [Project](/reference/project) | Build output |
| --- | --- | --- |
| File | `datapackage.json` | `dist/datapackage.json` |
| Purpose | How to build the tables | How to open the finished tables |
| `resources` in the sample | Three CSV inputs | Four Iceberg tables |
| `main.sales` | `fdl:build` points to `models/sales.sql` | A resource points to Iceberg metadata |
| Storage | Keep the definition and sources in Git | FDL saves a commit |

`dist/datapackage.json` omits `version`. Give the commit a name with `fdl tag 1.0.0`. Running `fdl publish ../releases/coffee_shop --tag 1.0.0` or `fdl export --site --tag 1.0.0` writes `"version": "1.0.0"` into the [release descriptor](/spec/).

### Project file `datapackage.json`

Follow the sales table, `main.sales`, through the `coffee_shop` example from [Getting Started](/getting-started). The project lists three CSV inputs in `resources` for customers, products and orders. The `fdl:build` section specifies the SQL file that builds the sales table and the columns it produces.

```json
{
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

This excerpt shows only the sales model. See the [complete project descriptor and SQL](/reference/project#sql-models) for the inputs and query.

### Build output `dist/datapackage.json`

After `fdl build` runs the SQL, the sales table appears as the fourth entry in `resources`. This excerpt shows only that entry, with an illustrative hash.

```json
{
  "resources": [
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
  ]
}
```

The column names and types match the project definition. The `path` now points to the Iceberg metadata for the finished table. Readers can open `main.sales` without running `models/sales.sql`.

## Table names in SQL

In the original project the sales table is `main.sales`. In a report that [installs the dataset](/guides/dependencies) as `cafe`, the same table has three name components.

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC
```

The report chooses the alias `cafe`. The dataset defines the schema `main` and the table `sales`. This lets the report [join tables from different datasets](/guides/join) even when their table names match.
