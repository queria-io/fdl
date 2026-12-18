---
title: Read a release and export results
---

A [repository and distribution](/spec/storage) may share a bucket. Keep development history private and grant readers access only to approved files.

Start with the release’s `datapackage.json`. It identifies one state of each table. You can query that state without knowing how the publisher built it or opening the publisher’s working catalog.

## Query by name

After [installing the towns as geo](/guides/dependencies), open `fdl preview` and use the browser editor. In [DuckDB](/integrations/duckdb), attach the release as `geo` first.

```sql
SELECT town
FROM geo.main.places
WHERE postal_code = '0012345'
ORDER BY town
```

Release `1.0.0` returns East and West. Release `1.0.1` returns East. The selected release determines which rows you see. A change in the publisher’s workspace cannot change the result of a pinned query.

## Choose an output format

Use your query tool to export the result as CSV for a spreadsheet, JSON for an application or Parquet for analysis. Export the selected rows and columns from the same release. An export does not create another dataset version. Record the release and query alongside it if you need to reproduce the result.

Read postal codes as text when reopening a CSV export to preserve the leading zeros.

## Working files and remote data

Keep the project definition and dependency lock with your source code. FDL stores the working catalog, commit history, tags and caches in `.fdl/`. Keep this directory locally to preserve history, but exclude it from Git and releases. Retain remote files for as long as a commit references them.

```text
places/
  datapackage.json
  datapackage.lock
  .fdl/
```

For a local handoff, [tag the commit and publish to a shared folder](/guides/share). With a writable remote store, the builder can write new data files directly there. A complete local copy is optional. If direct writes are unavailable, stage new files locally until upload.

For example, a remote release can contain these objects. The paths are relative to its release directory.

```text
places/versions/1.0.0/
  datapackage.json
  profiles/main/places.json
  tables/main/places/
    metadata/
    data/
```

The relative path `tables/main/places/metadata/00001.metadata.json` in a descriptor at `https://data.example.org/places/versions/1.0.0/datapackage.json` resolves to the pinned Iceberg metadata under that release. Readers never need the author’s `.fdl/`.

## Publish one consistent state

Publish one authoritative reference per table. Pin the tables, descriptions and [profiles](/reference/profiles) together. Readers must never choose between a working catalog and a published copy, or discover rows by listing all the Parquet files in a directory. A listing can include replaced files and miss deletions.

See [builds and releases](/concepts/storage) for how DuckLake tables become Iceberg tables.

Reuse immutable Parquet files only when column IDs, types, defaults, permissions and row visibility agree. Materialize inline rows and translate deletes or rewrite affected files. Reject publication if the Iceberg result differs. Protect every retained release from cleanup in both systems.

Check access using the recipient’s permissions. Keep credentials outside the dataset. Offline use requires all referenced files and metadata to be available locally.

## Using an Iceberg REST catalog

Local builds, including dbt builds, and SQL queries open files directly without starting a catalog server or listening on a local port. Only an explicit `fdl preview` starts a local web server for the browser. A query engine can also use a managed Iceberg REST catalog to discover tables by name. Uploading files to the catalog’s bucket does not guarantee registration. Before sharing files, check whether the provider accepts existing metadata, supports the table’s format version and applies its deletes correctly.

The catalog’s current table can advance independently. To reproduce a release, follow the metadata pinned in `datapackage.json` for every table. Check both catalog permissions and access to the underlying objects.

Choose one writer for each table. Before enabling snapshot expiration or cleanup, verify that maintenance protects every file required by retained releases. If the catalog cannot protect those files, isolate its managed tables from the release files.
