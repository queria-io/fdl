---
title: Package format
---

This specification defines a portable release. Readers start at `datapackage.json`. No project files or registry access are required to read its local tables.

## Descriptor

Use a UTF-8 [Data Package](https://datapackage.org/standard/data-package/) object. Reject duplicate JSON keys. Require `name`, `version` and a nonempty `resources` array. Apply the [project naming rules](/reference/project). Preserve source attribution and license scope. Exclude secrets, build scripts and working catalogs.

Each resource describes one table.

| Field | Requirement |
| --- | --- |
| `name` | Unique `schema.table` |
| `type` | `table` |
| `format` | `parquet` |
| `path` | Unique relative file path from the descriptor directory |
| `hash` | `sha256:` followed by 64 lowercase hex digits over the file bytes |
| `bytes` | Optional exact byte length |

Reject absolute paths, empty segments, `.` and `..` before normalization. Reject escapes through decoding or symlinks. Preserve column order, types, nulls and duplicate rows, including the schema of an empty table. Reject conflicting schema declarations. Row order is unspecified.

## Publication and reads

Verify the complete build before replacing local output. At `PREFIX/VERSION/`, create resources first and conditionally create the descriptor last. A competing writer can succeed only with identical bytes. Fail if the destination cannot enforce that condition. Retry incomplete uploads without changing earlier releases.

Resolve any mutable pointer once per session. Verify descriptor and file digests separately. Partial reads cannot establish a whole-file digest. Roll back by selecting a retained release. Protect files reachable from any retained release during cleanup.
