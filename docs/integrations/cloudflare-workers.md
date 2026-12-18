---
title: Cloudflare Workers
---

Use [Workers Static Assets](https://developers.cloudflare.com/workers/static-assets/) to serve the viewer. Static assets return the entire file with `200 OK` for [Range requests](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/). For partial reads, keep the release on a host that serves byte ranges.

## Connect the viewer to a release

Replace the URL with your [published descriptor](/guides/share).

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

Point the Wrangler setting `assets.directory` at the exported `site/` directory. Allow the viewer’s origin in the data host’s CORS policy. After deployment, run a query in the viewer and inspect the browser network panel. A range request for a Parquet file should reach the data host and return `206 Partial Content`.
