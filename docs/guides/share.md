---
title: Share a release
description: Save a versioned release and serve its files over HTTP.
---

Start in the `places/` directory from [Getting started](/getting-started). Stop the preview with Ctrl+C if it is running.

## Save a version

```sh
fdl push ../releases/places
```

FDL appends the version of the built package to the destination. You can rebuild `dist/` while readers continue to use the saved release.

```text
../releases/places/1.0.0/
├── datapackage.json
└── places.parquet
```

Copy the whole `1.0.0/` directory to another machine. Give the recipient the path to `datapackage.json`. Its entry for `main.places` locates `places.parquet` relative to that file. Keep the files together when you move the directory.

## Serve files over HTTP

1. Choose a new path such as `/places/1.0.0/`. Check who can read that path before uploading any data.
2. Upload `places.parquet` first. Verify that readers can fetch it, then upload `datapackage.json` last.
3. Share the versioned URL, for example `https://data.example.org/places/1.0.0/datapackage.json`.

For clients that read parts of a Parquet file, check that the host honors byte ranges. Replace the example URL with your own.

```sh
curl -sS -D - -o /dev/null -r 0-3 https://data.example.org/places/1.0.0/places.parquet
```

Look for status `206` and a `Content-Range` starting with `bytes 0-3/`. A `200` response can transfer the entire file.

## Retry an interrupted push

Repeat the same `fdl push` with the same build. FDL accepts identical files and refuses to overwrite different content. If the data changed, assign a new version in [datapackage.json](/reference/project) and rebuild. Keep older releases available to projects that depend on them.

Next, [install this release in another project](/guides/dependencies).
