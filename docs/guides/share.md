---
title: Share a release
description: Save a versioned release and serve its files over HTTP.
---

Start in the `places/` directory from [Build a table from CSV](/guides/csv). Stop the preview with Ctrl+C if it is running.

## Save a version

```sh
fdl tag 1.0.0
fdl push ../releases/places --tag 1.0.0
```

`fdl tag` names the current commit. `fdl push` transfers only the files needed for that commit and writes `datapackage.json` last with `version` set to `1.0.0`. It skips model execution and leaves commit history behind. You can rebuild `dist/` while readers continue to use the saved release.

```text
../releases/places/1.0.0/
├── datapackage.json
└── tables/main/places/
    ├── metadata/
    │   ├── 00001.metadata.json
    │   └── …
    └── data/
        └── …
```

Give readers the path to `datapackage.json`. In this example, the entry for `main.places` pins `tables/main/places/metadata/00001.metadata.json` relative to the descriptor. Readers open that Iceberg table without access to the working DuckLake catalog.

## Send a commit for review

Destination permissions control access. For review, use a private destination and replace `ID` in `fdl push ../review/places --commit ID` with the ID of the single commit to transfer.

To distribute the approved commit, replace the tag command above with `fdl tag 1.0.0 --commit ID`. Even if another build finishes during review, the tag still selects the reviewed commit.

## Serve files over HTTP

1. Choose the final release URL and check permissions before uploading. Iceberg metadata and manifests can contain absolute URIs. Copying a local directory to a new host can leave references pointing to the original location.
2. Prepare the Iceberg table for its destination. Write or reuse immutable files. With reader permissions, verify the pinned snapshot’s manifest list, manifests, data files and any applicable delete files. Check that a query returns the expected rows.
3. Verify the metadata digest in the descriptor, then publish `datapackage.json` last. Share its versioned URL, for example `https://data.example.org/places/1.0.0/datapackage.json`.

To check byte ranges, replace the example URL with a Parquet data file URI from a manifest.

```sh
curl -sS -D - -o /dev/null -r 0-3 https://data.example.org/places/1.0.0/tables/main/places/data/part-00001.parquet
```

Look for status `206` and a `Content-Range` starting with `bytes 0-3/`. A `200` response can transfer the entire file.

## Retry an interrupted push

Repeat `fdl push` with the same tag. FDL accepts identical files and refuses to overwrite different content. If the data changed, rebuild and assign a [new tag](/concepts/versioning). Keep older releases available to projects that depend on them.

Next, [install this release in another project](/guides/dependencies).
