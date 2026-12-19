---
title: Share a release
description: Save a versioned release and serve its files over HTTP.
---

Share the `places` dataset from [Build a table from CSV](/guides/csv) so another project can install it.

## Save a release

In `places/`, press Ctrl+C if the preview is running. Tag the commit you checked and include the dataset name in the destination path.

```sh
fdl tag 1.0.0
fdl publish ../releases/places --tag 1.0.0
```

`fdl tag` names the current commit. To select another commit, replace the first line with `fdl tag 1.0.0 --commit ID`.

`fdl publish` saves only the files needed for the selected release. It skips script execution. You can publish without running `fdl push`, which [shares development history](/concepts/versioning).

```text
../releases/places/
├── latest
└── versions/
    └── 1.0.0/
        ├── datapackage.json
        ├── profiles/  # When profiles are included
        └── tables/
```

This example saves files locally. Permissions at the destination stay the same. To list the dataset in a catalog, see [Publish to a registry](/guides/registry).

## Install from another project

Give readers the versioned path to `datapackage.json`. Try these commands in an empty directory next to `releases/`.

```sh
fdl install ../releases/places/versions/1.0.0/datapackage.json --as geo
fdl preview
```

Open the printed URL and look up a postal code in the SQL editor.

```sql
SELECT town FROM geo.main.places WHERE postal_code = '0012345' ORDER BY town;
```

The sample returns `East` and `West`. Press Ctrl+C to stop the preview.

## Add an older version

The `latest` file points to the default release descriptor. In the first example it contains `versions/1.0.0/datapackage.json`. FDL does not compare version numbers.

For example, suppose you’ve published `1.0.1` and still have an unpublished tag named `0.9.0`. Run this command in `places/` with `--no-latest` to keep `latest` pointing to `1.0.1`.

```sh
fdl publish ../releases/places --tag 0.9.0 --no-latest
```

Updating `latest` leaves existing installations unchanged. Keep older releases available so projects can use them until [readers switch versions](/guides/dependencies#switch-releases-installed-by-url-or-local-path).

## Retry an interrupted publication

Repeat `fdl publish` with the same destination and tag. FDL reuses identical files and refuses to overwrite different content. If you corrected the data, rebuild and assign a new tag.

If someone switches `latest` to another release during publication, FDL keeps your release and reports that the switch failed. Retrying preserves the other publisher’s change.

## Serve a release over HTTPS

When hosting on [Amazon S3](/integrations/amazon-s3) or [Cloudflare R2](/integrations/cloudflare-r2), choose the public URL and access permissions first. Iceberg metadata can contain absolute paths. Copying a local directory can leave references pointing to the original location.

1. Check that data and metadata references match the [storage layout](/spec/storage). Verify access to all required files, including delete files, with reader permissions.
2. Recompute affected hashes and recorded byte counts after changing references. Transfer and verify every resource, including profiles and attachments. Create the versioned `datapackage.json` without overwriting it. Update `latest` last, only if unchanged since publication began.
3. Share the fixed URL with readers. Use it in place of the local path in the earlier install command.

```sh
fdl install https://data.example.org/places/versions/1.0.0/datapackage.json --as geo
```

### Check byte range support

Replace the example URL with the URL of a Parquet file on your host.

```sh
curl -sS -D - -o /dev/null -r 0-3 https://data.example.org/places/versions/1.0.0/tables/main/places/data/part-00001.parquet
```

Look for status `206` and a `Content-Range` starting with `bytes 0-3/`. A `200` response can transfer the entire file.
