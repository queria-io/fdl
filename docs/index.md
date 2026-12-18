---
title: FDL · Frozen Data Lake
sidebar:
  label: Overview
---

FDL (Frozen Data Lake) is a package manager for datasets. You can add a published dataset to a project by name and version, much like installing a library with npm.

Suppose a map app and a research report both use a city’s population data. The app can pick up monthly updates while the report keeps the version used to calculate its published figures. Each project chooses when to update.

FDL distributes datasets as [static databases](/concepts/static-database). Readers run SQL locally, so publishers don’t have to operate a query server.

[How datasets get from publishers to projects](/concepts/standards)

## What you can do with FDL

- Use [CSV files](/guides/csv) or [generate data with scripts](/guides/scripts) and [document tables and columns](/guides/metadata).
- Distribute related tables as [one dataset](/concepts/datasets) and reproduce an analysis with [the same version](/guides/dependencies).
- Publish a [static site with a built-in viewer](/guides/site) or open the dataset directly in [DuckDB](/integrations/duckdb).
- [Publish to a registry](/guides/registry) so readers can find the dataset in its catalog.

## Open the example in your browser

After [installing FDL](/getting-started), build the sample dataset and start the preview.

```sh
fdl init --example
cd coffee_shop
fdl build
fdl preview
```

Open the URL printed by the CLI to browse tables and run SQL in your browser.

[Getting Started](/getting-started) walks you through exploring the catalog and sharing the dataset by URL.

See [Why FDL?](/why-fdl) to compare FDL with sharing files, offering an API, or granting direct database access.
