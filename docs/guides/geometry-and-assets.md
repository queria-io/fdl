---
title: Geometry and asset columns
description: Publish a location and a file for each row of a table.
---

This example publishes a park entrance and a text file with directions. Start in an empty folder with FDL, the DuckDB 2.0 CLI and `shasum`.

If Git’s `user.name` is unset, set the environment variable `FDL_AUTHOR_NAME` to the name you want to publish.

## Prepare the file

An asset column holds the SHA-256 hash of a file in lowercase hexadecimal. Put the file in `data/assets/` with the hash as its name, followed by its extension. Keep the hash in the same shell for the next steps.

```sh
mkdir parks && cd parks
fdl init
mkdir -p data/assets
echo 'Use the north gate.' > directions.txt
hash=$(shasum -a 256 directions.txt | cut -d ' ' -f 1)
cp directions.txt "data/assets/$hash.txt"
```

## Make a geometry column

Write the location as a `GEOMETRY` column in Parquet. The second column holds the hash of the directions.

```sh
duckdb -c "
COPY (SELECT 'POINT (1 2)'::GEOMETRY AS shape, '$hash' AS directions)
TO 'entrances.parquet' (FORMAT PARQUET, GEOPARQUET_VERSION 'BOTH');
"
fdl table add entrances.parquet
```

`fdl table add` prints `any` for `shape`. Iceberg records the exact `geometry` type. FDL publishes top-level geometry columns from `fdl table add` and DuckLake as Iceberg v3 geometry. FDL reads the coordinate reference system (CRS) from the Parquet `GEOMETRY` annotation and keeps the coordinates as written. The default CRS is `OGC:CRS84` (longitude, latitude). Use the same CRS across all files for a column.

## Mark the asset column and publish

Save this as `entrances.fdl.yml` in `parks`:

```yaml
table: main.entrances
columns:
  - name: directions
    asset: true
```

```sh
fdl host add site --url http://localhost:8471/
fdl commit
fdl publish
cat "site/assets/$hash"
```

The last command prints `Use the north gate.` Readers can get the file at `assets/<hash>` under the host URL. Each file appears once in the commit manifest with `fdl:role` set to `asset`. Its `fdl:about` lists the tables that refer to it.

`fdl commit` checks new files against their hashes and skips files that no row names. It can reuse files from the previous commit. A missing new file stops the commit.

## Read the point

Serve the published directory with a static HTTP server supporting Range requests.

In another terminal, run this SQL in DuckDB:

```sql
-- Replace <commit> with the ID returned by fdl url.
INSTALL spatial; LOAD spatial;
INSTALL iceberg; LOAD iceberg;
ATTACH 'x' AS parks (TYPE iceberg, ENDPOINT 'http://localhost:8471/rest/<commit>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
SELECT ST_AsText(shape), directions FROM parks.main.entrances;
```

The result contains `POINT (1 2)` and the hash of the file. Stop the server with Ctrl+C in the first terminal.
