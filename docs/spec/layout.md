---
title: Layout
description: The files of a dataset, their paths, and the content of fdl.json.
---

## Paths

Paths are relative to the root and separated by `/`. The names FDL gives files and folders are lower case. The schema and table levels under `tables/` and `profiles/` are the names DuckLake records, as they are. A schema, table or view name holds no `.` or `/`, so that `schema.table` names one table and each name is one folder; a writer refuses to freeze a version otherwise. DuckDB takes names that differ only in case as the same name, so one schema never holds two of them. The root is what a bare Git repository is on a server, for example `s3://bucket/lake/`.

```
<root>/
  fdl.json                         dataset settings
  HEAD                             the default branch: "ref: refs/heads/main"
  refs.json                        every ref and the version it holds, for readers that cannot list
  refs/
    heads/<name>                   branches. They move; HEAD names the one readers see by default
    tags/<name>                    tags. Never moved once made
  versions/<version ID>/
    version.json                   the version record, written last
    metadata.db                    the frozen metadata
    tables.json                    the tables and views, their data files and columns, and FDL's declarations
    profiles/<schema>/<table>.json a summary of each table, measured from the data (optional)
    expired.json                   the past-retention mark (only once expired)
    <others>                       files a host adds
  tables/<schema>/<table>/ducklake-<uuid>.parquet   data files (shared, immutable). DuckLake may put them deeper
  assets/<sha256>                  files the rows of a table point at (shared, immutable)
```

`HEAD` and everything under `refs/` have no extension, as in Git. Their content is UTF-8 text.

The root must not hold a DuckLake metadata file outside `versions/`, and must never hold a working metadata file. Either would give readers a state that was never published.

Files with other names may sit at the root. Readers must ignore them.

A dataset's root must not be under another dataset's root. Deleting the outer dataset's shared objects would take the inner one's files for objects no version reaches.

## fdl.json

```json
{
  "fdl": "0.1"
}
```

| Field | Required | Meaning |
| --- | --- | --- |
| `fdl` | must | The version of this specification ([Versions of this specification](/spec#versions-of-this-specification)). A reader must not read a major version it does not know |

`fdl.json` is created with `If-None-Match: *`, so starting a dataset twice leaves the first one's settings in place.

How long versions are kept is not declared here. It is the host's decision. Readers ignore other fields.
