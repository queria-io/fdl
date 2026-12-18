---
title: Share a release
description: Save a versioned release and serve its files over HTTP.
---

Start in the `places/` directory from [Build a table from CSV](/guides/csv). Stop the preview with Ctrl+C if it is running.

## Optional team review

Use `fdl push ../private/places` to send the current commit and its reachable history to a private team repository. A reviewer can run `fdl clone --repository ../private/places review`, enter `review/` and run `fdl preview --commit ID` with the proposed commit ID. Use `fdl pull` for subsequent updates. It stops if the histories diverge.

## Save a version

You can publish a local commit without a remote repository. To select a reviewed commit, replace the first line with `fdl tag 1.0.0 --commit ID`.

```sh
fdl tag 1.0.0
fdl publish ../releases/places --tag 1.0.0
```

`fdl tag` names the current commit. `fdl publish` transfers only the files needed for that commit and writes the release descriptor `datapackage.json` with `version` set to `1.0.0`. It skips script execution and leaves commit history behind. You can rebuild `dist/` while readers continue to use the saved release.

After the release is complete, `fdl publish` writes `versions/1.0.0/datapackage.json` to `latest`. Use `--no-latest` when adding an older release. Set access permissions at the destination. To list the dataset in a catalog, [publish to a registry](/guides/registry) using its name.

This example uses a standalone copy. Even on shared storage, [reuse a data file](/spec/storage) only if readers may access the entire file and its contents and retention are guaranteed.

```text
../releases/places/versions/1.0.0/
├── datapackage.json
└── tables/main/places/
    ├── metadata/
    │   ├── 00001.metadata.json
    │   └── …
    └── data/
        └── …
```

Give readers the path to `datapackage.json`. In this example, the entry for `main.places` pins `tables/main/places/metadata/00001.metadata.json` relative to the descriptor. Readers open that Iceberg table without access to the working DuckLake catalog.

## Serve files over HTTP

1. Choose the final release URL and check permissions before uploading. Iceberg metadata and manifests can contain absolute URIs. Copying a local directory to a new host can leave references pointing to the original location.
2. Prepare the Iceberg table for its destination. Write or reuse immutable files. With reader permissions, verify the pinned snapshot’s manifest list, manifests, data files and any applicable delete files. Check that a query returns the expected rows.
3. Verify the metadata digest in the descriptor, then publish `datapackage.json` before updating `latest`. Share its versioned URL, for example `https://data.example.org/places/versions/1.0.0/datapackage.json`.

To check byte ranges, replace the example URL with a Parquet data file URI from a manifest.

```sh
curl -sS -D - -o /dev/null -r 0-3 https://data.example.org/places/versions/1.0.0/tables/main/places/data/part-00001.parquet
```

Look for status `206` and a `Content-Range` starting with `bytes 0-3/`. A `200` response can transfer the entire file.

## Retry an interrupted publication

Repeat `fdl publish` with the same tag. A retry cannot roll back a newer `latest`. FDL accepts identical files and refuses to overwrite different content. If the data changed, rebuild and assign a [new tag](/concepts/versioning). Keep older releases available to projects that depend on them.

Next, [install this release in another project](/guides/dependencies).
