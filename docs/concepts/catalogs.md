---
title: Data catalogs
---

A catalog lets readers search and browse datasets published to a [registry](/concepts/registries).

When a city [publishes](/guides/registry) population figures and a facilities directory, both appear in its catalog. No one needs to edit the listing.

## Explore a dataset

Select a dataset to [inspect its tables and columns](/reference/catalog). Both `fdl preview` and `fdl export --site` provide this single-dataset viewer.

## What happens when only the population figures change?

Suppose queria.io periodically reads the city’s registry to update search results. This is called [harvesting](/spec/registry).

When the city publishes new figures, FDL adds the release to the population dataset’s version list. It computes a `hash` from the contents of that file and records the value in the city catalog.

On the first sync, queria.io checks both datasets. On later syncs, it reads the city catalog and compares the hashes with the values saved on the last successful sync.

| Dataset | Version list `hash` | Action |
| --- | --- | --- |
| Population | Changed | Fetch the list and verify the new release |
| Facilities | Unchanged | Reuse the verified information |

If neither changed, reading the city catalog is enough. Readers install from the source registry shown in search results.

## Optional subcatalogs

Most registries need only one catalog. A large city can group datasets by department. The city catalog then records the hash of each department’s catalog. Harvesters can skip an unchanged department and all its datasets.
