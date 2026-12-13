---
title: Reading
description: How a reader resolves a ref, checks a version and attaches its metadata, reads an earlier version or the version a branch held at a time, and what may be cached.
---

## Steps

Before the steps, a reader reads `fdl.json` and checks that it knows its major version ([Versions of this specification](/spec#versions-of-this-specification)).

A reader that does not know which ref to ask for may read `refs.json` to find the names (see [Refs](/spec/refs#refsjson)).

1. Read `HEAD`, or the ref asked for. If the content starts with `ref: `, read the ref it names
2. Read `versions/<ID>/version.json` for the ID found. Check that its `id` matches and that the reader knows its `fdl` major version
3. If `versions/<ID>/expired.json` exists, stop: the version is past retention or withdrawn
4. Open `versions/<ID>/metadata.db`, read-only

```sql
ATTACH 'ducklake:https://example.org/lake/versions/019a3c4e-…/metadata.db' AS lake (
  DATA_PATH 'https://example.org/lake/tables/', OVERRIDE_DATA_PATH true, READ_ONLY
);
```

## An earlier version

A reader reads an earlier version by the same steps, with that version's ID: from a tag, from `parents`, from a list of versions, or by a time ([A version as of a time](#a-version-as-of-a-time)). Each version's metadata holds the dataset at its own snapshot, so going back to a version is opening its metadata, not travelling back in time inside another one.

```sql
ATTACH 'ducklake:https://example.org/lake/versions/019a2f10-…/metadata.db' AS lake_v11 (
  DATA_PATH 'https://example.org/lake/tables/', OVERRIDE_DATA_PATH true, READ_ONLY
);
```

- A reader must not read an earlier version by `AT (VERSION => n)` or `ducklake_snapshots()` in the metadata of a later version. A metadata file holds only its own snapshot ([The frozen metadata](/spec/versions#the-frozen-metadata)).
- To compare two versions, a reader attaches both metadata files under different names
- A version past retention or withdrawn has no metadata to open (step 3)

## A version as of a time

A reader asked for what a branch held at a time T, rather than for a version by its ID, finds the version as follows:

1. Resolve `HEAD`, or the branch asked for, as step 1 of [Steps](#steps) does
2. From the version found, follow the first entry of `parents` back, reading each `version.json`. The first version whose `created_at` is at or before T is the one
3. Read that version by [Steps](#steps) from step 2. When no version on the line was made at or before T, the branch held no version at T, and the reader says so instead of reading one

- Only the first parent is followed, as for the history of a branch ([version.json](/spec/versions#versionjson)). A version a merge brought in is not one the branch held, even when it was made before T: until the merge, the branch held the merge's first parent
- `created_at` and T are compared as instants, not as text. A T without an offset is in UTC, as `created_at` is, and a date alone is the start of that day in UTC
- A version made at T exactly counts. Versions made in the same second are told apart by their place on the line, not by `created_at`
- The walk stops at the first version it finds, so a version further back whose `created_at` is later, as a writer with a wrong clock can make, is not chosen. A reader stops with an error at a version whose `created_at` is not a time, rather than passing over it
- When the version found is past retention or withdrawn, the reader stops (step 3 of [Steps](#steps)) and does not read an older version in its place. Such a version keeps its `version.json`, so the walk goes on through it
- FDL records when each version was made, not when a ref moved. The version found is the one the branch held at T when each version was pushed as it was made and the branch moved only forward. A version made earlier than it was pushed, a branch moved forward to versions made on another branch, and a branch moved back ([Moving refs](/spec/refs#moving-refs)) can each make it differ from what a reader saw at T. A host that needs exactly what a branch held at a time records it itself, or pins the version with a tag

## Views that read other datasets

A view's SQL may read tables of other datasets, under the names `dependencies` of [tables.json](/spec/versions#tablesjson) gives. Before it reads such a view, a reader attaches each entry under its name, by the steps above: the version `version` names, or the version `HEAD` names when it has none. A writer writes `version` at each commit, so a reader reads the data the view was committed with. When that version is past retention or withdrawn (step 3), the reader attaches the version `HEAD` names instead.

```sql
ATTACH 'ducklake:https://example.org/census/versions/019a2f10-…/metadata.db' AS census (
  DATA_PATH 'https://example.org/census/tables/', OVERRIDE_DATA_PATH true, READ_ONLY
);
```

A reader that does not read the view need not attach them.

## Data path

The metadata's `data_path` is the absolute URL of the data folder where the writer published. A reader must pass `DATA_PATH '<root>tables/'` and `OVERRIDE_DATA_PATH true`, where `<root>` is wherever it reads the dataset from. The statement is then the same at the origin and at a mirror, and a dataset copied to another host is read without changing its metadata files.

## Checking the metadata

A metadata file is written by whoever can write the dataset, and DuckDB reads every file it names with the reader's credentials. Before a reader attaches a metadata file with credentials that reach more than the dataset, it should check that:

- the metadata's sha256 is `metadata.sha256` in `version.json`
- every data file it names is recorded relative to the data path, with no empty, `.` or `..` segment

A metadata file that names a file by an absolute path, or outside `tables/`, makes the reader fetch whatever it points at.

Over HTTP, a reader sends its token only to the origin of the dataset, and only over `https` unless the host is the reader's own machine. A redirect to another origin goes without the token.

## Caching

- A version's files never change except as described in [Versions](/spec/versions), so its metadata may be cached forever
- `HEAD`, `refs/` and `refs.json` must not be cached
- `expired.json` may appear later. A cache of a version folder should be dropped when it does

Over HTTP, `HEAD` and `refs/` are served as `Content-Type: text/plain; charset=utf-8` with `Cache-Control: no-store`.

## A metadata file at a fixed URL

A host may serve the metadata of the version `HEAD` holds at `<root>/metadata.db`, for readers that do not know FDL. It must then send the version ID in an `FDL-Version` response header. This metadata is served, not stored: the store holds no metadata outside `versions/`.
