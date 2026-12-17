---
title: Amazon S3
---

Assign each release its own prefix, such as `coffee_shop/1.0.0/`. Choose the reader-facing HTTPS address before [publishing the files](/guides/share). If a CDN fronts the bucket, use the CDN address consistently in the release.

## Read a public release

For an already public release, replace the example [S3 bucket and region](https://docs.aws.amazon.com/AmazonS3/latest/userguide/VirtualHosting.html) and run these commands in a separate FDL project.

```sh
fdl install https://example-bucket.s3.us-west-2.amazonaws.com/coffee_shop/1.0.0/datapackage.json --as cafe
fdl sql "SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC"
```

For the coffee shop example, expect Latte (15) and Espresso (12). To check partial reads, request a single [GetObject byte range](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html) from a referenced Parquet file. Verify the response at the URL readers actually use, including any CDN.
