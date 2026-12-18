---
title: Dataset release format
---

This specification defines a portable release. Readers start at `datapackage.json`. No project files or registry access are required to read its local tables.

Each published table uses Apache Iceberg with Parquet data files. When shipping [profiles](/reference/profiles), guides or attachments, publish them under the same immutable release before the descriptor. Use [one published state](/reference/storage) per table.

This specification applies to a tagged commit distributed by `fdl publish` or `fdl export --site`. The tag supplies `version`. Local `dist/datapackage.json` omits `version`. [Repository sync](/spec/storage) preserves development history without creating an installable or registrable release.

Include only the profiles, sample rows and indexes saved in the selected commit. Adding them later requires a new commit and tag. Adapt destination-specific references and hashes while preserving the data and generated content.

## Descriptor

Use a UTF-8 [Data Package 2.0](https://datapackage.org/standard/data-package/) object. Reject duplicate JSON keys. Require `name`, `version` and a nonempty `resources` array. Apply the [project naming rules](/reference/project). Preserve source attribution and license scope. Exclude secrets, build scripts and working catalogs.

Set the root `$schema` to `https://datapackage.org/profiles/2.0/datapackage.json`. Validate the descriptor against this profile, then check the FDL rules below. The profile alone cannot verify unique resource names or read an Iceberg snapshot.

Omit `fdl:scripts` and input CSV dialects. Include [`fdl:dependencies`](/spec/lock) only for explicitly shared dependencies, with exact pins. Readers never execute project code.

Each resource describes one table.

| Field | Requirement |
| --- | --- |
| `name` | Unique `schema.table` |
| `type` | `table` |
| `format` | `iceberg` |
| `path` | Unique relative file path from the descriptor directory |
| `schema.fields` | Ordered field names and logical types matching the pinned Iceberg schema |
| `hash` | `sha256:` followed by 64 lowercase hex digits over the file bytes |
| `bytes` | Optional exact byte length |

For resource paths, reject absolute paths, empty segments, `.` and `..` before normalization. Reject escapes through decoding or symlinks. Preserve column order, types, nulls and duplicate rows, including the schema of an empty table. Reject conflicting schema declarations. Row order is unspecified.

FDL defines how `format: iceberg` maps the metadata file to a logical table. A general Data Package reader can inspect the descriptor but needs Iceberg support and this mapping to query rows.

## Table identity

Resolve `path` to an immutable Iceberg metadata JSON file. The resource hash and size cover that file alone. Read its current schema and current snapshot, including applicable deletes. A table without a snapshot has no rows. Never follow a newer metadata file or a version hint. A schema change can leave the snapshot ID unchanged.

Finalize all referenced locations for the destination. Validate access to manifests, data and delete files under the reader’s storage policy. Verify all tables against one consistent source state before publication. DuckLake builds use one frozen snapshot. Readers need only the published Iceberg tables and descriptor. Retain every referenced object for the lifetime of the release.

## Example release

This example shows the distribution copy after building the [source descriptor](/reference/project), tagging the commit `1.0.0` and publishing it. The digest and size below are placeholders. Compute both from the exact Iceberg metadata file bytes.

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "places",
  "version": "1.0.0",
  "resources": [
    {
      "name": "main.places",
      "type": "table",
      "path": "tables/main/places/metadata/00001.metadata.json",
      "format": "iceberg",
      "schema": {
        "fields": [
          {"name": "postal_code", "type": "string"},
          {"name": "town", "type": "string"}
        ]
      },
      "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
      "bytes": 4096
    }
  ]
}
```

## Publication and reads

A local directory and a remote prefix use the same relative paths. Verify the complete build before replacing local output. For direct writes, verify existing objects and transfer only missing files. Writing data before the descriptor delays discovery through the dataset. It does not restrict direct access to objects. Set permissions before writing. For `fdl publish`, create resources under `PREFIX/versions/VERSION/` first and conditionally create the descriptor last. A competing writer can succeed only with identical bytes. Fail if the destination cannot enforce that condition. Retry incomplete uploads without changing earlier releases.

Resolve any mutable pointer once per session. Verify descriptor and file digests separately. Partial reads cannot establish a whole-file digest. Roll back by selecting a retained release. Protect files reachable from any retained release during cleanup.
