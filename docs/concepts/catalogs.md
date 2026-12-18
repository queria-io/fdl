---
title: Data catalogs
---

A city updates its population figures monthly and its facilities directory whenever a building opens or moves. Each dataset has its own FDL project, so the city can release new figures without rebuilding the directory.

To list both datasets on the city website, [build a catalog](/guides/registry) from their published `datapackage.json` URLs. Manage the list of URLs separately from the projects.

## Publishing the catalog

`fdl catalog build` generates `index.html` for readers and a [DCAT 3 listing](/spec/catalog), `catalog.jsonld`, for other services. The tables stay at their original locations.

To list a new population release, add its URL, regenerate the catalog and deploy it at the same address. A static host is sufficient.

## Finding a dataset

Visitors choose a dataset from the city’s list. To inspect its tables and columns, use the [viewer](/reference/catalog) provided by `fdl preview` or `fdl export --site` in the individual project.

If the city [enables Queria sync](/integrations/queria), readers can search across cities. A [registry](/concepts/registries) resolves a name and version to a release location.
