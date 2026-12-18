---
title: FDL · Frozen Data Lake
sidebar:
  label: Overview
---

FDL (Frozen Data Lake) is a package manager for datasets. You can add a published dataset to a project by name and version, much like installing a library with npm.

FDL distributes datasets as [static databases](/concepts/static-database). Readers run SQL locally, so publishers don’t have to operate a query server.

[Vision — Use datasets like libraries](/vision) · [How datasets get from publishers to projects](/concepts/standards)

## What you can do with FDL

- Use [CSV files](/guides/csv) or [generate data with scripts](/guides/scripts) and [document tables and columns](/guides/metadata).
- Distribute related tables as [one dataset](/concepts/datasets) and reproduce an analysis with [the same version](/guides/dependencies).
- Publish a [static site with a built-in viewer](/guides/site) or open the dataset directly in [DuckDB](/integrations/duckdb).
- [Publish to a registry](/guides/registry) so readers can find the dataset in its catalog.

## Try FDL

In [Getting Started](/getting-started), join sales and cost datasets in DuckDB to calculate gross profit by product.

See [Why FDL?](/why-fdl) to compare FDL with sharing files, offering an API, or granting direct database access.
