---
title: Data catalogs
---

A data catalog helps you find datasets published to a [registry](/concepts/registries). Select a dataset to see who published it and which versions are available.

## When a dataset appears in the catalog

Suppose a city [publishes](/guides/registry) population figures and a facilities directory to its registry. The catalog lists two datasets. Publishing new population figures adds an entry to the population dataset’s version list. The catalog still lists two datasets.

FDL generates the catalog from the registry’s `main` branch. Changes under review appear once they have been approved, merged into `main` and deployed.

## Inspect tables and columns

Open the [dataset viewer](/reference/catalog) to read column descriptions and run SQL in your browser.

Locally, `fdl preview` lets you explore a saved commit and installed datasets. Use `fdl export --site` to generate a [static site](/guides/site) for a single release. Both commands leave the registry catalog unchanged.

## Find datasets across registries

A city can publish population figures in its own registry and make them discoverable on queria.io. In this setup, queria.io periodically reads the city’s catalog and adds verified releases to its search results. This process is called [harvesting](/spec/registry). Only FDL-compatible registries approved by the administrator are eligible.

Search results identify the source. Readers install the dataset from the city’s registry. The release stays with the city and is never republished as a queria.io release.

## Fetch only the lists that changed

For each dataset, the city’s catalog (`/datapackage.json`) records the location of its version list and a `hash` calculated from the contents of that file.

On the first sync, queria.io follows every listing. On subsequent syncs, it reads the city’s catalog and compares entries with the last verified results. Suppose only the population figures changed.

| Dataset | Version list `hash` | Action |
| --- | --- | --- |
| Population | Changed | Fetch the list and verify the new release |
| Facilities | Unchanged | Reuse the verified information |

Reuse also requires a matching URL and identity and a saved verification record. A large registry can group datasets into subcatalogs by department so the harvester can skip an entire unchanged department.

If a request or verification fails, the previous search results stay in place. A missing entry alone does not count as a withdrawal. The harvester removes a release from search results once it verifies that the city explicitly withdrew it.
