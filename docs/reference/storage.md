---
title: Read a release and export results
---

Start with the release’s `datapackage.json`. It identifies one state of each table. You can query that state without knowing how the publisher built it or opening the publisher’s working catalog.

## Query by name

After [installing the towns as geo](/guides/dependencies), use the same query for every release.

```sql
SELECT town
FROM geo.main.places
WHERE postal_code = '0012345'
ORDER BY town
```

Release `1.0.0` returns East and West. Release `1.0.1` returns East. The selected release determines which rows you see. A change in the publisher’s workspace cannot change the result of a pinned query.

## Choose an output format

Use your query tool to export the result as CSV for a spreadsheet, JSON for an application or Parquet for analysis. Export the selected rows and columns from the same release. An export does not create another package version. Record the release and query alongside it if you need to reproduce the result.

In the [portable example](/spec/), the descriptor points to a complete Parquet file. Read postal codes as text when reopening a CSV export to preserve the leading zeros.

## Publish one consistent state

Publish one authoritative reference per table. Pin the tables, descriptions and [profiles](/reference/profiles) together. Readers must never choose between a working catalog and a published copy, or discover rows by listing all the Parquet files in a directory. A listing can include replaced files and miss deletions.

For example, when a publisher works in DuckLake and prepares an Iceberg snapshot for distribution, the publisher checks the snapshot against the source, including deletes and column changes. Only the published state belongs in the reader’s path. The publisher must protect the metadata and files of every retained release during compaction and cleanup.

Check access using the recipient’s permissions. Keep credentials outside the package. Offline use requires all referenced files and metadata to be available locally.
