---
title: Publish a dbt model
description: Build a Parquet file with dbt-duckdb and publish it with the model and column descriptions.
---

FDL reads the data from a file or a DuckLake catalog. It reads the descriptions from the dbt manifest. This example uses dbt Core, dbt-duckdb and the [FDL CLI](/getting-started#install).

## Create the project

Start in an empty folder.

```sh
fdl init --name shop
fdl host add
mkdir models
```

Save this as `dbt_project.yml`:

```yaml
name: shop
version: '1.0.0'
config-version: 2
profile: shop
```

Put `profiles.yml` beside it:

```yaml
shop:
  target: local
  outputs:
    local:
      type: duckdb
      path: shop.duckdb
      schema: main
```

Save this as `models/sales.sql`. The model writes its rows to `sales.parquet` in the project directory.

```sql
{{ config(
    materialized='table',
    post_hook="COPY {{ this }} TO 'sales.parquet' (FORMAT PARQUET)"
) }}
select 1 as id, 1200 as amount
union all
select 2, 800
```

Describe the model and its columns in `models/sales.yml`:

```yaml
version: 2
models:
  - name: sales
    description: One row per sale
    config:
      meta:
        title: Sales
        primary_key: [id]
    columns:
      - name: id
        description: Sale identifier
      - name: amount
        description: Total price including tax
```

## Build and publish

Add these properties to `datapackage.json`. Keep the fields that FDL wrote.

```json
{
  "language": "en",
  "licenses": ["CC-BY-4.0"],
  "fdl:dbt": { "manifest": "target/manifest.json" }
}
```

```sh
dbt build --profiles-dir .
fdl add sales.parquet
fdl check
fdl preview
```

Check that `main.sales` has the title `Sales` and two described columns. FDL imports descriptions from enabled `table`, `incremental` and `view` models. It matches the schema and alias in the manifest to the table name. Define each property in one place. Add `*.fdl.yml` to `.dbtignore` if you keep FDL descriptions under a dbt model path.

Set `FDL_AUTHOR_NAME` to the author name you want readers to see, or set Git’s `user.name`.

```sh
fdl commit
fdl publish
```

Repeat the build, import and checks after each change. For a project that writes [DuckLake tables](/guides/publishing#build-on-a-ducklake-catalog), configure `fdl:ducklake` and skip `fdl add`.

FDL records dependencies between published models in `fdl:dependsOn`. To include the compiled SQL, review `compiled_code` in the manifest first. It can contain paths and variable values. Set `"sql": true` inside `fdl:dbt` to publish it as `fdl:sql` with the next change to data or descriptions.

## Declare keys and joins

Write `unique_keys` and `foreign_keys` in `config.meta`. `fdl commit` checks them against the data, so readers can rely on the join.

```yaml
models:
  - name: sales
    config:
      meta:
        primary_key: [id]
        foreign_keys:
          - fields: [store_id]
            reference: { resource: main.stores, fields: [store_id] }
```

The columns that `reference` names have to be the primary key or a unique key of that table. `fdl preview` lists the keys in the `unique` and `foreign_key` constraints and in the `unique` and `relationships` tests of your models, in a form that you can copy. To use the constraints as they are, set `"import_constraints": true` inside `fdl:dbt`.
