---
title: Create a dataset
---

Build the `coffee_shop` dataset from [Getting Started](/getting-started) using the CSV files bundled with [FDL](/installation). To use your own files, see [Build a table from CSV](/guides/csv).

## Create the sample project

Run these commands in a directory with no file or folder named `coffee_shop`.

```sh
fdl init --example
cd coffee_shop
```

The `data/` directory contains CSV files for customers, products, orders and sales. All four are already listed in `resources` in [datapackage.json](/concepts/datasets), so you can skip `fdl add`.

For example, `data/sales.csv` already contains units sold and revenue by product. Its table name is `main.sales`.

## Build the dataset

```sh
fdl build
```

FDL reads the four CSV files and validates the column names and types. On success, it saves all four tables in one local [commit](/concepts/storage) and prints the commit ID.

The project’s `datapackage.json` still lists the input files. You can find the built tables in `dist/datapackage.json`. Nothing has been published yet.

## Check sales in the preview

```sh
fdl preview
```

Open the displayed URL in a browser and run this query in the [catalog’s SQL editor](/reference/catalog). For a table you built in this project, use `main.sales` without the dataset name.

```sql
SELECT product, units, revenue
FROM main.sales
ORDER BY revenue DESC;
```

| product | units | revenue |
| --- | ---: | ---: |
| Latte | 3 | 15 |
| Espresso | 4 | 12 |

Press Ctrl+C in the terminal to stop the preview. If you edit the CSV files, run `fdl build` again before reopening the preview.

## Next steps

- [Describe tables and columns](/guides/metadata)
- [Publish the dataset](/guides/publish)
