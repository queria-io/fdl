---
title: Reading
description: Read the latest or a pinned version of a published dataset with DuckDB, and find its tables and descriptions.
---

Use the `shop` dataset from [Getting started](/getting-started) through version `1.1.1`. Run `fdl serve` in `shop` and leave it running. Open another terminal for the commands below.

## Attach the dataset

`fdl url --sql` prints the statement that attaches a dataset to DuckDB. List the versions, then print the SQL for the latest version and for version `1.1.0`.

```sh
fdl log --from http://localhost:8000
fdl url --sql --from http://localhost:8000
fdl url --sql --from http://localhost:8000 1.1.0
```

Start DuckDB. Replace `<commit>` throughout this page with the ID of `1.1.0` from `fdl log`. Use separate names to attach both Iceberg REST catalogs in one session. The first query returns four rows, the second three. DuckDB 2 warns that `endpoint` is deprecated.

```sql
INSTALL iceberg; LOAD iceberg;

ATTACH 'shop' AS shop (TYPE iceberg, ENDPOINT 'http://localhost:8000/rest',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
ATTACH 'shop_pinned' AS shop_pinned (TYPE iceberg, ENDPOINT 'http://localhost:8000/rest/<commit>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');

SELECT * FROM shop.main.sales;
SELECT * FROM shop_pinned.main.sales;
```

- `/rest` names the latest version at the time of `ATTACH`. Readers may cache that answer for 60 seconds. Attach again to pick up a new version
- DuckDB versions before 2.0 need `DEFAULT_SCHEMA 'main'` to find the tables in `main`. `fdl url --sql` adds it if the version has a table in `main`. Leave it out for a dataset without that schema, because DuckDB 2.0 refuses to attach if the default schema does not exist

## Find the versions

`fdl log --from http://localhost:8000` lists the versions with their commit IDs. They are also in `http://localhost:8000/datapackage.json`, as `fdl:version` and `fdl:commit`:

```sql
SELECT r."fdl:version" AS version, r."fdl:commit" AS commit
FROM (SELECT unnest(resources) AS r FROM read_json('http://localhost:8000/datapackage.json'));
```

The latest version is the one with the highest number.

## Read one table without the catalog

Every table of a commit has Iceberg metadata at a fixed path, `catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json`:

```sql
SELECT * FROM iceberg_scan('http://localhost:8000/catalog/<commit>/main.sales/metadata/v1.metadata.json');
```

## Read the descriptions

The commit manifest holds the titles and descriptions of the dataset, its schemas, tables and columns, with their translations. SQL can read them:

```sql
SELECT r.name, r.title
FROM (SELECT unnest(resources) AS r FROM read_json('http://localhost:8000/commits/<commit>.json'))
WHERE r."fdl:files" IS NOT NULL;
```

The query fails if no table of the commit has a title, because the column `title` is then missing.

`fdl push` also writes the title and description of each table and column to the Iceberg metadata, as the `comment` of the table and the `doc` of the column. Iceberg has no translations, so it holds the dataset's language.

## Profiles

A profile lets you preview a table without downloading its Parquet files. The table's `fdl:profile` in the commit manifest gives the path from the host root, the size in bytes and the SHA-256 hash. Read the row count and the first rows of the sales table:

```sql
SET VARIABLE profile_path = (
    SELECT r."fdl:profile".path
    FROM (SELECT unnest(resources) AS r
          FROM read_json('http://localhost:8000/commits/<commit>.json'))
    WHERE r.name = 'sales'
);
SELECT "rows", head
FROM read_json('http://localhost:8000/' || getvariable('profile_path'));
```

| Key | Contents |
| --- | --- |
| `rows` | Number of rows |
| `head` | Up to 10 rows, omitting geometry, JSON, binary and nested columns |
| `columns` | Column names, types and statistics such as the number of nulls and the range of numeric values |
| `geometry` | For the first geometry column, the bounding box, geometry types and a GeoJSON sample from up to 500 rows, when available |

For numbers, text, dates and times, `values` lists each distinct value and its count. Above 2,000 distinct values it lists only the 10 most common. In that case, `distinct_count` is an estimate for tables with more than a million rows.

`fdl commit` reuses the profile when the files and columns stay the same. It skips hidden tables and warns if it cannot generate a profile. Check for `fdl:profile` before using it in a reader.

## Geometry columns

Geometry columns are published as Iceberg v3 geometry. With the DuckDB `iceberg` and `spatial` extensions loaded, a query can use functions such as `ST_Area(shape)` directly on a geometry column named `shape`. See [Geometry and asset columns](/guides/geometry-and-assets) for an example.

## Attach the DuckLake catalog

For datasets built with DuckLake, see [Attach the DuckLake catalog](/guides/migrating-from-v1#attach-the-ducklake-catalog).
