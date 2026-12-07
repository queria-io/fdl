---
title: Mirrors
description: Copying a dataset to another host, keeping the copy up to date, and reading from it.
---

A mirror is a copy of a dataset on another host. Since versions and data files never change, mirroring is copying files that are not there yet and then the refs.

## Copying

Copy in the same order a push writes, so a reader of the mirror never follows a ref to a version that is not all there:

1. data files under `tables/` and assets under `assets/` that the mirror lacks
2. version folders under `versions/` that the mirror lacks, `version.json` last in each
3. `fdl.json`, if it changed
4. `refs/`, `HEAD` and `refs.json`

```bash
aws s3 sync s3://origin/towns/tables/   s3://mirror/towns/tables/
aws s3 sync s3://origin/towns/assets/   s3://mirror/towns/assets/
aws s3 sync s3://origin/towns/versions/ s3://mirror/towns/versions/
aws s3 cp   s3://origin/towns/fdl.json  s3://mirror/towns/fdl.json
aws s3 sync s3://origin/towns/refs/     s3://mirror/towns/refs/ --delete
aws s3 cp   s3://origin/towns/HEAD      s3://mirror/towns/HEAD
aws s3 cp   s3://origin/towns/refs.json s3://mirror/towns/refs.json
```

A mirror holds the origin's versions under the same IDs, so a tool can tell the two URLs hold the same dataset by the versions they share.

`fdl mirror` does this in one command, from any origin fdl can read (`https://`, `s3://` or a folder) to any store it can write. It copies the version the origin's default branch holds, and the data files and assets that version reaches, in the order above. Run it again to follow the origin: what is there is skipped, so only new files are copied. Requests for files to the origin are spaced out to 200 a minute (`--per-minute`), which stays under the per-IP limit of a host that serves without a token. `--prune` deletes the files in the copy that the copied version does not read.

```bash
export AWS_ENDPOINT_URL=https://<account>.r2.cloudflarestorage.com   # for R2
fdl mirror https://data.example.org/towns/ s3://mirror/towns/
```

A mirror is for reading. Pushing to both the origin and a mirror would give them different histories.

## Reading from a mirror

The metadata records where the writer published its data files: the origin's data folder, as an absolute URL. A reader of the mirror gives DuckDB the mirror's data folder instead:

```sql
ATTACH 'ducklake:https://mirror.example.org/towns/versions/019a3c4e-…/metadata.db' AS towns (
  DATA_PATH 'https://mirror.example.org/towns/tables/', OVERRIDE_DATA_PATH true, READ_ONLY
);
```

Without `OVERRIDE_DATA_PATH true`, DuckDB refuses to use a data path other than the one the metadata records. Readers always pass both options, at the origin too, so the same statement works anywhere with only the root changed.

## Checking what was copied

`version.json` records the size and sha256 of the metadata. A mirror can check each metadata file after copying it. Parquet files are named by a UUID and carry their own checksums, and DuckLake records each file's size in the metadata.

Anyone can write a `version.json`, so a checksum shows the copy matches the record, not that the record came from the origin.

## Expired versions and withdrawn data

When the origin takes a version out of retention, the mirror sees `expired.json` appear and the metadata disappear on the next copy. Copy `expired.json` and delete the metadata files the origin deleted. A mirror that keeps them serves versions its origin no longer does.

An `expired.json` with `"reason": "withdrawn"` means the origin removed data that must not be published. Delete the metadata files, and the data files and assets named in its `deleted`, without waiting. Do not copy those objects again from anywhere. `fdl withdraw <mirror> --objects expired.json --yes` does this.
