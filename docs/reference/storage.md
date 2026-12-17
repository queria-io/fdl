---
title: Table storage
description: Choose between shipping files and sharing access to an existing snapshot.
---

Choose how readers will reach the data before publishing a release. If they need to work offline or keep a copy after the source changes, give them the complete [portable package](/spec/). If they already have access to a large managed table, sharing a fixed snapshot can avoid copying its data.

## What to keep

| Storage | What identifies the data | What readers need |
| --- | --- | --- |
| Bundled Parquet | The relative path and file digest in the descriptor | The release directory with its files intact |
| Apache Iceberg | The table identity, a fixed metadata file and the selected table snapshot | A compatible reader and access to the metadata, manifests, data and applicable delete files |
| DuckLake | The catalog identity and a snapshot within that catalog | A compatible reader and access to the retained catalog state and its referenced files |

The portable format specifies bundled Parquet. Direct access to Iceberg or DuckLake depends on the reader. A directory listing of Parquet files can include obsolete rows or miss deletions. Read through the table format to reconstruct the selected state.

## Release a consistent set of tables

Suppose a report joins towns and deliveries. A package release fixes both inputs, their descriptions and the corresponding [profiles](/reference/profiles). Iceberg snapshots belong to individual tables. In DuckLake, tables in one catalog can share a snapshot. Check that the selected inputs agree before releasing the report.

When a town name changes, release the corrected towns with the same deliveries if they still match. Keep the original selection available to reproduce the earlier report.

## Retention and access

- Before expiring snapshots or cleaning up after compaction, protect every file needed by retained releases. A recorded snapshot ID alone cannot prevent deletion.
- Check access using the recipient’s permissions. Keep credentials outside the package. Remote references require connectivity unless all required metadata and files are available locally.
- Reuse storage statistics only when they describe the selected rows and account for deletions. File bounds alone cannot tell you how often each town occurs.
