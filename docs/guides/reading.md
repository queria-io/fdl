---
title: Reading
description: Read the latest or a pinned version of a published dataset with DuckDB, and find its tables and descriptions.
---

A published dataset is read over HTTP. This page uses `<url>` for the reader URL of the host, such as `https://data.example.org/shop`.

## Attach the dataset

`fdl url --sql` prints the statement that attaches a dataset to DuckDB. The first command reads the latest version, and the second one version 1.2.0:

```sh
fdl url --sql --from <url>
fdl url --sql --from <url> 1.2.0
```

The statement attaches to the Iceberg REST catalog that every host serves. Without `fdl`, write it yourself: `/rest` is the latest version, and `/rest/<commit>` is one version.

```sql
INSTALL iceberg; LOAD iceberg;

ATTACH 'shop' AS shop (TYPE iceberg, ENDPOINT '<url>/rest',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none');
ATTACH 'shop_pinned' AS shop_pinned (TYPE iceberg, ENDPOINT '<url>/rest/<commit>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none');

SELECT * FROM shop.main.sales;
SELECT * FROM shop_pinned.main.sales;
```

- `/rest` names the latest version at the time of `ATTACH`. Readers may cache that answer for 60 seconds. Attach again to pick up a new version
- Before DuckDB 2.0, add `DEFAULT_SCHEMA 'main'` to `ATTACH` to find the tables of the schema `main`. `fdl url --sql` adds it if the version has a table in `main`. Leave it out for a dataset without that schema, because DuckDB 2.0 refuses to attach if the default schema does not exist

## Find the versions

`fdl log --from <url>` lists the versions with their commit IDs. They are also in `<url>/datapackage.json`, as `fdl:version` and `fdl:commit`:

```sql
SELECT r."fdl:version" AS version, r."fdl:commit" AS commit
FROM (SELECT unnest(resources) AS r FROM read_json('<url>/datapackage.json'));
```

The latest version is the one with the highest number.

## Read one table without the catalog

Every table of a commit has Iceberg metadata at a fixed path, `catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json`:

```sql
SELECT * FROM iceberg_scan('<url>/catalog/<commit>/main.sales/metadata/v1.metadata.json');
```

## Read the descriptions

The commit manifest holds the titles and descriptions of the dataset, its schemas, tables and columns, with their translations. SQL can read them:

```sql
SELECT r.name, r.title
FROM (SELECT unnest(resources) AS r FROM read_json('<url>/commits/<commit>.json'))
WHERE r."fdl:files" IS NOT NULL;
```

The query fails if no table of the commit has a title, because the column `title` is then missing.

`fdl push` also writes the title and description of each table and column to the Iceberg metadata, as the `comment` of the table and the `doc` of the column. Iceberg has no translations, so it holds the dataset's language.

## Geometry columns

Geometry columns are published as Iceberg v3 geometry. With the DuckDB `iceberg` and `spatial` extensions loaded, a query can use functions such as `ST_Area(shape)` directly on a geometry column named `shape`.

## Attach the DuckLake catalog

A dataset built with DuckLake keeps a copy of its catalog with every commit. Readers can attach it as it is:

```sql
ATTACH 'ducklake:<url>/commits/<commit>.db' AS shop (READ_ONLY);
```

The entry `fdl:ducklakeCatalog` of the commit manifest names the copy. It holds the latest snapshot only.

DuckDB 1.5 and later can open the copy of a catalog in version 1.0 of the DuckLake format, also when DuckDB 2.0 wrote the catalog. A catalog that DuckDB 2.0 created has version 1.1, and reading it needs DuckDB 2.0.
