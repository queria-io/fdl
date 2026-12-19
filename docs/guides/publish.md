---
title: Publish a dataset
---

Publish the [dataset you built](/guides/create) on your own site or [directly on queria.io](#publish-directly-on-queriaio). Run the publishing commands in `coffee_shop/`.

## Choose a version

Check that you can share all four tables and any attachments under their licenses. [Tag the commit](/concepts/versioning) you reviewed.

```sh
fdl tag 1.0.0
```

You can now refer to the current commit as `1.0.0`. The data is still local.

## Publish on your own site

Create a [static site](/guides/site) where readers can browse the tables. To let readers use `fdl install` from another project, set `--base-url` to the HTTPS URL where you’ll host the site. Replace the example URL and keep the trailing slash.

```sh
fdl export --site --tag 1.0.0 --base-url https://data.example.org/coffee_shop/1.0.0/
```

This creates `site/` locally. Deploy only its contents to the specified URL using a host such as [GitHub Pages](/integrations/github-pages). If you move the site, export it again with the new URL.

Open the published page and check that all four tables appear. Share the page URL with readers who want to browse the data.

### Install from another project

Give readers who want to analyze the data locally the URL of `dataset/datapackage.json` on your site. To try it, replace the example URL and run these commands in an empty directory.

```sh
fdl install https://data.example.org/coffee_shop/1.0.0/dataset/datapackage.json
fdl duckdb --ui
```

Run this query in DuckDB UI to check the sales data.

```sql
SELECT * FROM coffee_shop.main.sales ORDER BY revenue DESC;
```

### List your site’s dataset on queria.io (optional)

Select your publisher on [queria.io](/integrations/queria) and register the fixed URL of `dataset/datapackage.json` above. Your site continues to serve the data. Keep the registered files unchanged and register each new version at a separate URL.

## Share only the data

If you don’t need a browser interface, use `fdl publish` to [send the release to storage](/guides/share). Publishing to [Amazon S3](/integrations/amazon-s3) or [Cloudflare R2](/integrations/cloudflare-r2) doesn’t add the dataset to a registry catalog.

## Publish directly on queria.io

If you want queria.io to store the data, you can publish immediately after tagging. You don’t need your own site.

Check that your [configured registry](/reference/configuration) is `queria.io` and authenticate with an account that can publish. In `coffee_shop/`, replace `example` with your publisher handle and run the command below.

```sh
fdl publish example/coffee_shop --tag 1.0.0
```

`fdl publish` sends the data and descriptions for the selected version. Your development history stays local. If you receive `pending` and a commit ID, the dataset appears in the catalog after [review and deployment](/guides/registry).

Once listed, others can install the same version with `fdl install example/coffee_shop@1.0.0`.
