---
title: Read a release and export results
---

A release’s `datapackage.json` identifies the state of each table to read. This example filters towns by postal code and saves the results as CSV.

## Query by name

Use version `1.0.0` of `places` from [Distribute a release](/guides/share). Run these commands in an analysis directory alongside `releases/`. If you already installed this release as `geo`, run only the second command.

```sh
fdl install ../releases/places/versions/1.0.0/datapackage.json --as geo
fdl duckdb
```

[`fdl duckdb`](/integrations/duckdb) attaches the release recorded in [datapackage.lock](/spec/lock) for read-only access. The project alias is `geo`, and the table in the release is `main.places`.

```sql
SELECT postal_code, town
FROM geo.main.places
WHERE postal_code = '0012345'
ORDER BY town;
```

```text
postal_code  town
0012345      East
0012345      West
```

After you [switch to the corrected release](/guides/dependencies) `1.0.1` and reopen DuckDB, the same SQL returns only East. Publishing a new release leaves `geo` pinned to `1.0.0` until you change it.

## Save query results to a file

Run `COPY` in the same DuckDB shell to write the column names and matching rows to `towns.csv` in the working directory.

```sql
COPY (
  SELECT postal_code, town
  FROM geo.main.places
  WHERE postal_code = '0012345'
  ORDER BY town
) TO 'towns.csv' (FORMAT CSV, HEADER);
```

Read `postal_code` as text when opening the CSV to preserve leading zeros. For other formats, replace the last line of the SQL above with one of the following.

| Format | Last line |
| --- | --- |
| Parquet | `) TO 'towns.parquet' (FORMAT PARQUET);` |
| JSON array | `) TO 'towns.json' (FORMAT JSON, ARRAY true);` |

Exporting results does not create a release. To reproduce the result later, save the SQL and `datapackage.lock` together and retain the referenced release.

The [`fdl preview` catalog](/reference/catalog) also accepts the `SELECT` above. Its read-only editor rejects `COPY`. Use the catalog’s CSV download to save the entire table.

## Release files

This [distribution](/spec/storage) includes optional [profiles](/reference/profiles). Readers do not need the author’s development history or `.fdl/` directory.

```text
places/versions/1.0.0/
  datapackage.json
  profiles/main/places.json
  tables/main/places/
    metadata/
      00001.metadata.json
    data/
```

Find the entry named `main.places` in the descriptor’s `resources`. Its `path` resolves relative to the descriptor, here to `tables/main/places/metadata/00001.metadata.json`. Its `hash` covers that metadata file.

Read the [Iceberg metadata pinned by the descriptor](/spec/). Scanning every Parquet file in a directory can include replaced or deleted rows.

Remote releases may still require network access at query time. Offline use requires local access to all referenced metadata, data files and delete files.

## Using an Iceberg REST catalog

FDL reads release files directly without an Iceberg REST catalog. To share tables with other tools through a catalog, check support for registering existing metadata, the table format version and deletes. Verify catalog and file permissions separately.

The catalog’s current state can change independently. To reproduce a release, use the metadata pinned for each table by the release descriptor. Choose one writer per table and [protect files from cleanup](/spec/storage) for all retained releases. Use separate storage if the catalog cannot protect those files.
