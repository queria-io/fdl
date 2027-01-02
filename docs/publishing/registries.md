---
title: Publish under a package name
description: Choose the URL readers will use and verify that a registry name resolves to the same release.
---

A registry gives readers a short name such as `city/shop`. If you already share a URL, readers can keep using it. FDL has no separate registration command.

## Choose the public address first

Suppose you control the HTTP base `https://data.example.org/packages/`. To host `city/shop`, serve the contents of the package folder at `https://data.example.org/packages/city/shop/`. Reserve that name for the same dataset ID. A storage prefix can differ from the public URL.

From a project containing data, prepare a local folder for that address. Adapt both paths to your site.

```sh
fdl host add ../site/city/shop --name web --url https://data.example.org/packages/city/shop/
fdl check
fdl publish --to web -m "First release"
```

This writes to the folder. Deploy it through your hosting service, with support for HTTP byte ranges. Keep writer records for subsequent builds and protect them from public access. For direct uploads, see [S3-compatible storage](/publishing/hosts). To restrict reads, see [authentication](/publishing/authentication).

## Verify as a reader

After deployment, resolve the same version in two ways. Compare the commit and manifest URL.

```sh
fdl url 1.0.0 --from https://data.example.org/packages/city/shop/
fdl url 1.0.0 --from city/shop --registry https://data.example.org/packages/
```

If a URL works but the name fails, check the base and the two path components. A name without a registry setting goes to Queria. Publishing to a folder does not register the name on Queria. See [registry resolution](/spec/registry) for the lookup rules.
