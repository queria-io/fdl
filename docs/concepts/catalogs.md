---
title: Data catalogs
---

A city updates its population figures monthly and its facilities directory whenever a building opens or moves. Each dataset has its own FDL project, so the city can release new figures without rebuilding the directory.

Create a separate catalog project for the city website. Use `fdl add` once per release to record its URL in the [catalog’s datapackage.json](/reference/project#catalog-definition). Review changes to that file to see which releases will appear on the site.

## Dataset and catalog projects

| Operation | Dataset | Catalog |
| --- | --- | --- |
| Initialize | `fdl init population` | `fdl init city-catalog --catalog` |
| `fdl add` | Add a CSV | Add a release URL |
| `fdl build` | Create tables | Generate a [DCAT 3 listing](/spec/catalog) |
| `fdl preview` | Inspect tables and columns | Review listed datasets |
| `fdl export --site` | Export a table viewer | Export a dataset directory |

## Publishing the catalog

`fdl build` reads the name and version of each release and generates `dist/catalog.jsonld`. The tables stay at their original locations.

Run `fdl export --site` and [deploy the contents of site/](/guides/registry) to a static host. When new figures are available, add just the new release URL, rebuild and redeploy.

## Finding a dataset

Visitors choose a dataset from the city’s list. To inspect its tables and columns, use the [viewer](/reference/catalog) provided by `fdl preview` or `fdl export --site` in the individual project.

If the city [enables Queria sync](/integrations/queria), readers can search across cities. A [registry](/concepts/registries) resolves a name and version to a release location.
