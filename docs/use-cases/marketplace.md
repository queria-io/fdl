---
title: Data marketplace
---

A supplier sells a regional price survey. Buyers can try a query on a public sample in the browser, then run the same calculation on the full survey after purchase.

In this example, the marketplace handles payments and purchase permissions and operates a private [FDL registry](/concepts/registries) for buyers.

## Publish a sample

Create [separate projects](/guides/create) for the sample (`prices_sample`) and the full survey (`prices`). In both projects, use a table named `main.prices` with a region name (`region`) and a price in yen (`price`). Keep the column names, types and units identical.

Import only rows and columns approved for public use into the sample. Visitors can read hidden columns in the site files.

```sh
cd prices_sample
fdl build
fdl tag 1.0.0
fdl export --site --tag 1.0.0
```

Check the tables, statistics, indexes and attachments for restricted information. [Serve only the contents of `site/`](/guides/site) and link to the site from the product page.

## Try a query before buying

Run this query in the sample site’s SQL editor. The averages cover only the rows in the sample.

```sql
SELECT region, avg(price) AS average_price
FROM main.prices
GROUP BY region
ORDER BY region;
```

## Publish the full survey to the private registry

Replace `https://market.example.org` and `survey` below with the registry URL and seller handle. Check that `--registry` points to the private registry. Sign in as the seller and switch from the sample project to the full survey project alongside it.

```sh
cd ../prices
fdl build
fdl tag 1.0.0
fdl publish survey/prices --tag 1.0.0 --registry https://market.example.org
```

If the command returns `pending`, wait for [review and deployment](/guides/registry).

The delivery service checks access to the purchased version for the descriptor and every referenced file. Before opening sales, verify that an account without a purchase cannot download files directly by URL. Keep credentials out of public descriptors and site assets.

## Use the purchased version

Buyers sign in as instructed by the marketplace and [install the purchased version](/guides/install) in their analysis directory.

```sh
fdl install survey/prices@1.0.0 --registry https://market.example.org
fdl duckdb --ui
```

In DuckDB UI, run the earlier query with `FROM prices.main.prices` in place of `FROM main.prices`. The first `prices` is the installed dataset name. The query now averages prices across the full survey.

Revoking access to the service cannot erase files a buyer has already downloaded.
