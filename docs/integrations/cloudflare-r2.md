---
title: Cloudflare R2
---

Use R2 to host a public release separately from the [static viewer](/guides/site). Choose a dedicated bucket for public files. Connect a [custom domain](https://developers.cloudflare.com/r2/buckets/public-buckets/) before preparing the release. Reserve `r2.dev` for development.

## Make the release readable

1. Follow the [HTTP publication steps](/guides/share) using the custom domain for all public references. Upload the release descriptor before updating `latest`.
2. If the viewer uses a different origin, configure [bucket CORS](https://developers.cloudflare.com/r2/buckets/cors/) for that origin. Allow the required read methods and expose `Content-Range`.
3. Replace the example URL with the public descriptor URL and generate the viewer.

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

Keep the entire version prefix available for as long as readers use it. Check bucket lifecycle rules before enabling automatic deletion.
