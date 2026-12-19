---
title: Cloudflare Workers
---

Serve the viewer with [Workers Static Assets](https://developers.cloudflare.com/workers/static-assets/) and let the browser read data directly from [Cloudflare R2](/integrations/cloudflare-r2). SQL runs in the browser, so you don’t need to write Worker code.

Static Assets returns the entire file even for [Range requests](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/). This example hosts the data separately so the browser can fetch portions of Parquet files.

## Export the viewer

Point to the `datapackage.json` of a [published release](/guides/share). Replace the example URL with the version-specific HTTPS URL.

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

With [`--from`](/guides/site), FDL records the descriptor URL and hash and writes the viewer to `site/` without copying the data. To switch versions, export the viewer with the new URL and deploy it again.

## Deploy with Wrangler

Create `wrangler.jsonc` next to the `site/` directory. Replace `name` with your Worker name.

```json
{
  "name": "coffee-shop",
  "compatibility_date": "2026-01-01",
  "assets": {
    "directory": "./site"
  }
}
```

[Configure CORS](/integrations/cloudflare-r2) on the data host so the viewer’s origin can fetch the descriptor and all referenced files. For example, if the viewer is at `https://coffee-shop.example.workers.dev/`, allow the origin `https://coffee-shop.example.workers.dev`.

Sign in to Cloudflare and [deploy](https://developers.cloudflare.com/workers/static-assets/get-started/) from the directory containing `wrangler.jsonc`.

```sh
npx wrangler deploy
```

## Check the deployed viewer

Open the network panel in your browser’s developer tools and run this query in the viewer’s SQL editor.

```sql
SELECT product, revenue FROM main.sales ORDER BY revenue DESC;
```

Check that the sales rows appear. The browser should fetch Parquet files from the data host. Requests with a `Range` header should receive `206 Partial Content`. You can also [test byte ranges separately](/guides/share).
