---
title: Amazon S3
---

Host a release on Amazon S3 so readers can install the dataset using the HTTPS URL of `datapackage.json`. This example publishes version `1.0.0` of `coffee_shop`.

## Upload the release

Choose the URL readers will use before [distributing the release](/guides/share). Replace the example [S3 bucket and region](https://docs.aws.amazon.com/AmazonS3/latest/userguide/VirtualHosting.html), `example-bucket` and `us-west-2`, with your own.

```text
coffee_shop/
├── latest
└── versions/1.0.0/
    ├── datapackage.json
    ├── profiles/  # When profiles are included
    └── tables/
```

1. Resolve Iceberg references for the destination. Recompute `hash` and any recorded `bytes` for changed metadata. Use the CDN URL throughout if you use a CDN.
2. Upload all release resources, including tables, profiles and attachments. Verify access with reader permissions, then create the version’s `datapackage.json` without overwriting existing content.
3. To make this version the default, write `versions/1.0.0/datapackage.json` to `coffee_shop/latest` only if the [initial condition](/spec/storage) still holds.

Configure read access separately. Publish each new version under a separate path. Keep older releases and their referenced files available while readers still use them.

## Install in a project

In an empty directory, install from the versioned URL and open [DuckDB UI](/integrations/duckdb).

```sh
fdl install https://example-bucket.s3.us-west-2.amazonaws.com/coffee_shop/versions/1.0.0/datapackage.json
fdl duckdb --ui
```

```sql
SELECT product, revenue FROM coffee_shop.main.sales ORDER BY revenue DESC;
```

Installing by URL pins the version. To switch releases, follow the [update instructions](/guides/dependencies).

### Open directly in DuckDB

With the [FDL extension](/integrations/duckdb) loaded, you can attach the same URL without running `fdl install`. Use the alias from `AS cafe` in your query.

```sql
ATTACH 'https://example-bucket.s3.us-west-2.amazonaws.com/coffee_shop/versions/1.0.0/datapackage.json' AS cafe (TYPE fdl);
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC;
```

## Read from a browser on another site

If the [static viewer](/guides/site) and data use different origins, add this rule under [Permissions → Cross-origin resource sharing (CORS)](https://docs.aws.amazon.com/AmazonS3/latest/userguide/enabling-cors-examples.html) in the S3 console. Replace the value in `AllowedOrigins` with the viewer’s origin.

```json
[
  {
    "AllowedOrigins": ["https://app.example.org"],
    "AllowedMethods": ["GET", "HEAD"],
    "AllowedHeaders": ["Range"],
    "ExposeHeaders": ["Content-Range"]
  }
]
```

Export the viewer to your local `site/` directory. The data stays on S3.

```sh
fdl export --site --from https://example-bucket.s3.us-west-2.amazonaws.com/coffee_shop/versions/1.0.0/datapackage.json
```

After deployment, [check byte range support](/guides/share) using the Parquet URL readers access. S3 [GetObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html) accepts a single byte range per request.
