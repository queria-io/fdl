---
title: Cloudflare R2
---

Host a release on Cloudflare R2 so readers can install it using the URL of `datapackage.json`. When you serve the viewer with [Cloudflare Workers](/integrations/cloudflare-workers), the browser reads the data directly from R2.

## Prepare a public bucket

Use a dedicated bucket for public files and connect a [custom domain](https://developers.cloudflare.com/r2/buckets/public-buckets/). Reserve `r2.dev` for development. Replace `data.example.org` below with your domain.

## Upload the release

Follow the [release distribution guide](/guides/share) to publish version `1.0.0` of `coffee_shop`. This example stores the data files alongside each version.

```text
coffee_shop/
├── latest
└── versions/1.0.0/
    ├── datapackage.json
    ├── profiles/  # When profiles are included
    └── tables/
```

1. Resolve Iceberg references for the destination. Recompute `hash` and any recorded `bytes` for changed metadata.
2. Upload all release resources, including tables, profiles and attachments. Verify access with reader permissions, then create the version’s `datapackage.json` without overwriting existing content.
3. To make this version the default, write `versions/1.0.0/datapackage.json` to `coffee_shop/latest` only if the [initial condition](/spec/storage) still holds.

In an empty directory, install from the versioned URL and open `coffee_shop.main.sales` in [DuckDB](/integrations/duckdb).

```sh
fdl install https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
fdl duckdb --ui
```

## Read data from another site

If the viewer and the data use different origins, open [Settings → CORS Policy](https://developers.cloudflare.com/r2/buckets/cors/) for the bucket and select `Add CORS policy`. Paste this policy into the JSON tab, replace the origin in `AllowedOrigins` with your viewer’s origin and save.

```json
[
  {
    "AllowedOrigins": ["https://coffee-shop.example.workers.dev"],
    "AllowedMethods": ["GET", "HEAD"],
    "AllowedHeaders": ["Range"],
    "ExposeHeaders": ["Content-Range"]
  }
]
```

CORS controls browser reads. It does not restrict direct access to public files.

Export the [viewer](/guides/site) to a local `site/` directory. This command references the published data without uploading anything to R2.

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

After deploying the viewer, open a table in your browser and [check byte range support](/guides/share). If CORS changes haven’t taken effect, check the cache for your custom domain.

## Publish a new version

Upload each version to a separate path and export the viewer again with the new descriptor URL. While projects depend on older versions, ensure [lifecycle rules](https://developers.cloudflare.com/r2/buckets/object-lifecycles/) retain their descriptors and referenced files.
