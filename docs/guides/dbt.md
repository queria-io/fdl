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
  "licenses": ["CC-BY-4.0"]
}
```

In a fresh checkout or CI job, register the host with `fdl host add` first. For an existing release, run `fdl ducklake fetch` to resume from its working catalog.

```sh
dbt build --profiles-dir .
fdl config dbt target/manifest.json
fdl table add sales.parquet
fdl check
```

Check that `main.sales` has the title `Sales` and two described columns. FDL imports descriptions from enabled `table`, `incremental` and `view` models. It matches the schema and alias in the manifest to the table name. Define each property in one place. Add `*.fdl.yml` to `.dbtignore` if you keep FDL descriptions under a dbt model path.

Set `FDL_AUTHOR_NAME` to the author name you want readers to see, or set Git’s `user.name`.

```sh
fdl publish
```

Repeat the build, import and checks after each change. For a project that writes [DuckLake tables](/guides/publishing#build-on-a-ducklake-catalog), run `fdl config ducklake metadata.db` and skip `fdl table add`.

FDL records dependencies between published models in `fdl:dependsOn`. To include the compiled SQL, review `compiled_code` in the manifest first. It can contain paths and variable values. Run `fdl config dbt target/manifest.json --sql` to publish it as `fdl:sql` with the next change to data or descriptions.

## Inspect and import keys

Run `fdl check` after generating the manifest. Each `declared` line shows a unique or foreign key that will be committed. A `candidate` line gives the dbt node and a JSON declaration you can save in a separate `*.fdl.yml` file. A `skipped` line explains why FDL could not use a test or constraint.

A column test such as `unique` or `relationships` can suggest a declaration. FDL skips filtered tests, expressions and nonstandard failure conditions. A relationship test alone does not prove the target is unique. Tests never add declarations to the commit. The incremental setting `unique_key` does not declare a key either.

To import model and column constraints of type `unique` and `foreign_key`, run this command. Add `--sql` to the same command if you also want to publish SQL.

```sh
fdl config dbt target/manifest.json --import-constraints
```

Use `to` and `to_columns` for foreign keys. FDL matches a literal model reference or an exact compiled relation name against the model's dependencies. It reports unsupported expressions or unresolved targets. Both tables must be present. Regenerate the manifest when you change a model.

You can also declare keys directly in a model's `config.meta`. This works without enabling constraint import. For example, if each store assigns its own sale numbers, use the following metadata on the sales model:

```yaml
config:
  meta:
    unique_keys:
      - [store_id, sale_number]
    foreign_keys:
      - fields: [store_id]
        reference:
          resource: main.stores
          fields: [id]
```

Declare `id` as a primary or unique key of `main.stores`. Declare each constraint once. Run `fdl check` to check the column mapping, then `fdl commit` to check the rows. See [keys in the manifest](/spec/layout#keys-in-the-commit-manifest).
