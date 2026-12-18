---
title: Publish a dataset
---

Start in `coffee_shop/` after [building the dataset](/guides/create). You can publish on your own site or [store the data directly on queria.io](#store-the-data-directly-on-queriaio).

## Choose a version to share

[Tag the commit](/concepts/versioning) you reviewed.

```sh
fdl tag 1.0.0
```

Before publishing, check that the license and permissions allow you to share all four tables and any attachments.

## Publish on your own site

Share the catalog and data together so anyone with the URL can browse the tables and run SQL. You don't need a queria.io account.

```sh
fdl export --site --tag 1.0.0
```

This creates `site/` locally. Deploy only its contents to a static host such as [GitHub Pages](/integrations/github-pages) or to object storage that serves files over HTTPS.

For example, if you deploy to `https://data.example.org/coffee_shop/1.0.0/`, open that URL with the preview stopped and check that all four tables appear. Share the URL with your readers.

To share just the data, [host the release](/guides/share) on [Amazon S3](/integrations/amazon-s3) or [Cloudflare R2](/integrations/cloudflare-r2).

### Use the release in another project

Give readers who use DuckDB locally the URL of `datapackage.json`. Replace the example URL with your own and run these commands in an empty directory.

```sh
fdl install https://data.example.org/coffee_shop/1.0.0/dataset/datapackage.json
fdl duckdb --ui
```

Run the following query. You should see Latte followed by Espresso.

```sql
SELECT * FROM coffee_shop.main.sales ORDER BY revenue DESC
```

## List your dataset on queria.io (optional)

A listing on [queria.io](/integrations/queria) lets readers find the dataset in the catalog and run `fdl install @example/coffee_shop`. Choose one option based on where you want to store the data.

### Keep the data on your site

Select your publisher on queria.io and register the `datapackage.json` URL from the previous step. Your site continues to serve the data. Keep the files for the registered version available and unchanged.

### Store the data directly on queria.io

To skip hosting your own site, go straight from tagging the release to this step. Authenticate with an account that can publish. In `coffee_shop/`, replace `@example` with your publisher handle and run:

```sh
fdl publish @example/coffee_shop --tag 1.0.0
```

queria.io stores the data and lists the dataset in its catalog. If you receive `pending`, wait for [review and deployment](/guides/registry).
