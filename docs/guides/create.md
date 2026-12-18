---
title: Create a dataset
---

Build the `coffee_shop` dataset from [Getting Started](/getting-started) using the sample CSV files. All you need is [FDL](/installation).

## Create a project

Run these commands in a directory that doesn't already contain `coffee_shop/`. FDL creates the project with four sample CSV files and a configuration file.

```sh
fdl init --example
cd coffee_shop
```

## Build and preview the dataset

[`fdl build`](/concepts/storage) converts the four CSV files into tables, validates them and saves a local commit. Nothing has been published yet.

```sh
fdl build
fdl preview
```

Open the displayed URL. In the [catalog](/reference/catalog), check that `main.sales` has the columns `product`, `units` and `revenue`.

Press Ctrl+C in the terminal to stop the preview.

## Next steps

- [Publish the dataset](/guides/publish)
- [Build a table from your own CSV](/guides/csv)
- [Describe tables and columns](/guides/metadata)
