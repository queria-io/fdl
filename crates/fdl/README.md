# fdl (v2)

A Rust implementation of FDL v2. It distributes a dataset from any place that serves static files, and standard Apache Iceberg readers can query it over HTTP.

This crate is not released yet. The Python CLI at the repository root is the current FDL.

## Commands

| Command | Role |
| --- | --- |
| `fdl init` | Create datapackage.json, README.md and .gitignore |
| `fdl add FILE [--name NAME]` | Import a CSV, JSON or Parquet file as a table |
| `fdl check` | Validate descriptions and table references |
| `fdl preview` | Show titles, column counts, described columns and guides |
| `fdl commit` | Freeze the dataset into an immutable commit |
| `fdl push [--to HOST] [COMMIT]` | Copy a commit to a host and write its Iceberg metadata |
| `fdl publish [--to HOST] [--minor \| --major] [COMMIT]` | Give a pushed commit a version and make it the latest |

## Try it

```sh
cargo build
fdl=target/debug/fdl
$fdl -C shop init
$fdl -C shop add sales.csv
```

Add a host to `shop/datapackage.json`. `url` is where the files will be served and `dir` is where FDL writes them:

```json
"fdl:publish": { "local": { "url": "http://localhost:8000/", "dir": "../site" } }
```

```sh
$fdl -C shop commit
$fdl -C shop push
$fdl -C shop publish
npx http-server site -p 8000 --cors
```

The version list is at `http://localhost:8000/datapackage.json`. Each table can be read with DuckDB:

```sql
INSTALL iceberg; LOAD iceberg;
SELECT * FROM iceberg_scan('http://localhost:8000/catalog/<commit>/sales/metadata/v1.metadata.json');
```

## Describe a dataset

Add these properties to the root `datapackage.json`, keeping the resources created by `fdl add`:

```json
{
  "$schema": "https://fdl.queria.io/schemas/dataset/v1.json",
  "language": "en",
  "title": { "en": "Shop", "ja": "店舗" },
  "description": "Orders and sales"
}
```

A plain title or description uses the dataset language (`und` if omitted). Use BCP 47 language tags for translations. The [dataset schema](schemas/dataset/v1.json) also covers sources, contributors, licenses and coverage.

Each description file identifies one schema or table. For example, put this in `docs/overview.fdl.yml`:

```yaml
$schema: https://fdl.queria.io/schemas/schema/v1.json
schema: main
title: Store records
```

For a table imported as `sales` with an `amount` column, create `docs/sales.fdl.md`:

```markdown
---
$schema: https://fdl.queria.io/schemas/table/v1.json
table: main.sales
title: Sales
columns:
  - name: amount
    description: Total price including tax
---
Each row represents one sale.
```

The Markdown body is the guide. For a description without a guide, use just the YAML in a `*.fdl.yml` file. FDL searches recursively, skipping hidden directories, `target`, `dbt_packages`, `node_modules` and `tables`. Moving a file does not change its subject.

Tables without descriptions are visible by default. To hide them from listings, add `"fdl:undescribed": "hidden"` to the root `datapackage.json`. Omit the setting to keep them visible. Any other value is an error. This setting affects `_meta.tables.hidden` and stays out of the commit manifest. Hidden tables remain queryable.

An explicit table or schema `hidden` value overrides this default. A hidden schema hides every table in it, even one with `hidden: false`. In a schema with `hidden: false`, only tables marked `hidden: true` are hidden.

To import dbt metadata, add `"fdl:dbt": {"manifest": "target/manifest.json"}` to the source package. Generate the manifest before checking. FDL matches models by schema and alias and imports model and column descriptions, primary keys, semantic properties, simple metrics and supported `config.meta` properties. Add `*.fdl.yml` to `.dbtignore` if those files are under dbt model paths.

```sh
fdl -C shop check
fdl -C shop preview
fdl -C shop commit
```

Define each property once across inline descriptions, files and dbt. Checks report conflicting locations, unknown subjects and columns, invalid values and document problems. Errors stop the commit. Warnings do not. Neither check nor preview writes project state.

The commit includes translations in the manifest and queryable `_meta` tables. Push writes their Iceberg metadata alongside the data tables. For example:

```sql
SELECT * FROM iceberg_scan('http://localhost:8000/catalog/<commit>/_meta.descriptions/metadata/v1.metadata.json');
```

FDL skips the legacy `_tabledoc` schema in DuckLake catalogs. It checks guides and documents locally. Their contents are not distributed yet, so `_meta.files` is empty.

## DuckLake catalogs

A dataset built with DuckLake can be committed as it is. Point `fdl:ducklake` at the catalog database and say where DuckLake's data path is on the host:

```json
"fdl:ducklake": { "catalog": "metadata.db", "path": "tables/" }
```

`fdl commit` reads the latest snapshot of the catalog and makes one resource per table, named `<schema>.<table>`. Commit manifests list data files only in `fdl:files`; resources have no `path`. The data files are referenced where DuckLake wrote them, so they must already be on the host or in the dataset directory. `fdl push` turns DuckLake delete files into Iceberg deletion vectors in one Puffin file per table.

JSON columns are distributed as strings and geometry columns as WKB binary, because the Iceberg library has no geometry type yet. Lists of primitive values become Iceberg lists. Inlined data, other nested columns and partition specs are not read yet; partitioned tables are written as unpartitioned Iceberg tables.

## Not implemented yet

Data profiles, `diff`, object storage hosts and the registry ping.
