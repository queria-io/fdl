---
title: Dataset release format
---

This specification defines a portable release. Readers start at `datapackage.json`. No project files or registry access are required to read its local tables.

Each published table uses Apache Iceberg with Parquet data files. When shipping [profiles](/reference/profiles), guides or attachments, publish them under the same immutable release before the descriptor. Use [one published state](/reference/storage) per table.

## Locating the release descriptor

`fdl build` writes `dist/datapackage.json` without a `version`. Publishing or exporting a tagged commit sets `version` to the tag name without rebuilding. `fdl push` only [syncs development history](/spec/storage).

| Command | Release descriptor |
| --- | --- |
| `fdl publish PREFIX --tag VERSION` | `PREFIX/versions/VERSION/datapackage.json` |
| `fdl publish HANDLE/NAME --tag VERSION` | File referenced by the selected version’s `path` in the [registry version list](/spec/registry) |
| `fdl export --site --tag VERSION` | `site/dataset/datapackage.json` |

To support `fdl install` from a [static site](/guides/site), specify the public HTTPS URL with `--base-url` during export. `fdl export --site --from URL` pins an existing descriptor’s URL and SHA-256 and exports only the viewer.

Include only the profiles, sample rows and indexes saved in the selected commit. Adding them later requires a new commit and tag. Adapt destination-specific references and hashes while preserving the data and generated content.

## Descriptor

Use a UTF-8 [Data Package 2.0](https://datapackage.org/standard/data-package/) object. Reject duplicate JSON keys. Require `name`, `version` and a nonempty `resources` array. Apply the [project naming rules](/reference/project). Preserve source attribution and license scope. Exclude secrets, build scripts and working catalogs.

Set the root `$schema` to `https://datapackage.org/profiles/2.0/datapackage.json`. Validate the descriptor against this profile, then check the FDL rules below. The profile alone cannot verify unique resource names or read an Iceberg snapshot.

Omit `fdl:scripts` and input CSV dialects. Include [`fdl:dependencies`](/spec/lock) only for explicitly shared dependencies, keyed by alias. Each entry requires `publisher`, `name`, `version`, an immutable HTTPS descriptor URL (`descriptor`) and its `hash`. Readers never execute project code.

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

This excerpt from the [coffee_shop 1.0.0 descriptor](/examples/coffee_shop/1.0.0/datapackage.json) shows only `main.sales` out of four tables. The digest and byte count cover the [Iceberg metadata JSON](/examples/coffee_shop/1.0.0/tables/main/sales/metadata/00001.metadata.json).

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "coffee_shop",
  "title": "Coffee Shop",
  "version": "1.0.0",
  "resources": [
    {
      "name": "main.sales",
      "type": "table",
      "format": "iceberg",
      "path": "tables/main/sales/metadata/00001.metadata.json",
      "hash": "sha256:595875cf946d049a23deeacbf91694263d15a634d969d291f571dd6531058501",
      "bytes": 1244,
      "schema": {
        "fields": [
          {"name": "product", "type": "string"},
          {"name": "units", "type": "integer"},
          {"name": "revenue", "type": "integer"}
        ]
      }
    }
  ]
}
```

## Publication and reads

A local directory and a remote prefix use the same relative paths. Verify the complete build before replacing local output. For direct writes, verify existing objects and transfer only missing files. Writing data before the descriptor delays discovery through the dataset. It does not restrict direct access to objects. Set permissions before writing.

For direct storage publication, verify the resources before conditionally creating the descriptor without overwriting it. Concurrent writes and retries for the same version succeed only if the bytes match. Finally, write the relative descriptor path as one line to `PREFIX/latest` only if the pointer has not changed since the upload began. Skip this update with `--no-latest`. Fail if the destination cannot enforce conditional writes.

Resolve any mutable pointer once per session. Verify descriptor and file digests separately. Partial reads cannot establish a whole-file digest. Roll back by selecting a retained release. Protect files reachable from any retained release during cleanup.
