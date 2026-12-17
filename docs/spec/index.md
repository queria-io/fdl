---
title: Package format
---

This specification defines a portable release. Readers start at `datapackage.json`. No project files or registry access are required to read its local tables.

The portable format below includes Parquet files. When shipping [profiles](/reference/profiles), guides or attachments, publish them under the same immutable release before the descriptor. Use [one published state](/reference/storage) per table.

## Descriptor

Use a UTF-8 [Data Package](https://datapackage.org/standard/data-package/) object. Reject duplicate JSON keys. Require `name`, `version` and a nonempty `resources` array. Apply the [project naming rules](/reference/project). Preserve source attribution and license scope. Exclude secrets, build scripts and working catalogs.

Each resource describes one table.

| Field | Requirement |
| --- | --- |
| `name` | Unique `schema.table` |
| `type` | `table` |
| `format` | `parquet` |
| `path` | Unique relative file path from the descriptor directory |
| `schema.fields` | Ordered field names and logical types matching the Parquet columns |
| `hash` | `sha256:` followed by 64 lowercase hex digits over the file bytes |
| `bytes` | Optional exact byte length |

Reject absolute paths, empty segments, `.` and `..` before normalization. Reject escapes through decoding or symlinks. Preserve column order, types, nulls and duplicate rows, including the schema of an empty table. Reject conflicting schema declarations. Row order is unspecified.

## Example release

A local build of the [source descriptor](/reference/project) produces `dist/datapackage.json`. The byte count and digest below refer to one encoding of the example data. Recompute both from the actual output.

```json
{
  "name": "places",
  "version": "1.0.0",
  "resources": [
    {
      "name": "main.places",
      "type": "table",
      "path": "places.parquet",
      "format": "parquet",
      "schema": {
        "fields": [
          {"name": "postal_code", "type": "string"},
          {"name": "town", "type": "string"}
        ]
      },
      "hash": "sha256:9b45c6848a7f8bcfae1f3dd4ea9b6798e331216462933fe2277e05ce5cba5046",
      "bytes": 376
    }
  ]
}
```

## Publication and reads

A local directory and a remote prefix use the same relative paths. Verify the complete build before replacing local output. For direct writes, verify existing objects and transfer only missing files. Writing data before the descriptor delays discovery through the package. It does not restrict direct access to objects. Set permissions before writing. At `PREFIX/VERSION/`, create resources first and conditionally create the descriptor last. A competing writer can succeed only with identical bytes. Fail if the destination cannot enforce that condition. Retry incomplete uploads without changing earlier releases.

Resolve any mutable pointer once per session. Verify descriptor and file digests separately. Partial reads cannot establish a whole-file digest. Roll back by selecting a retained release. Protect files reachable from any retained release during cleanup.
