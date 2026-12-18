---
title: Registry API
---

Both queria.io and static registries serve a release listing at the root `datapackage.json`. Publication generates this file using the Data Package 2.0 [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/). The file does not exist before the first publication.

## GET /datapackage.json

This [Registry Protocol](/spec/registry) example uses a placeholder digest.

```text
GET /datapackage.json HTTP/1.1
Host: registry.example.org
```

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "profile": "data-package-catalog",
  "resources": [
    {
      "name": "coffee-shop-1",
      "profile": "data-package",
      "format": "json",
      "path": "example/coffee_shop/versions/1.0.0/datapackage.json",
      "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
      "fdl:handle": "example",
      "fdl:publisher": "https://registry.example.org/publishers/p42",
      "fdl:name": "coffee_shop",
      "fdl:version": "1.0.0",
      "fdl:default": true
    }
  ]
}
```

## Resolve a release

Each entry in `resources` describes one release. Its `name` is an alias unique within the listing. The following steps resolve `@example/coffee_shop@1.0.0`.

1. Match `fdl:handle` (without the leading `@`), `fdl:name` and `fdl:version`. Check that the permanent publisher ID in `fdl:publisher` belongs to the registry origin.
2. Fetch the [release descriptor](/spec/) at `path`. Use an immutable HTTPS URL or a fixed path relative to the listing.
3. Compare the SHA-256 of the retrieved bytes with `hash`. Verify the dataset name and version.

The optional fields `fdl:default` and `fdl:withdrawn` are booleans. An unversioned [DuckDB attachment](/integrations/duckdb) uses the single active release with `fdl:default` set to `true`. A missing or withdrawn exact version fails without fallback.

## Harvesting

Read the original listing directly from an administrator-approved FDL registry. Verify the publisher origin, descriptor, table references and readability. Attribute search results to their source. Exclude harvested entries from your own listing.

On withdrawal, retain the release information and set `fdl:withdrawn` to `true`. Remove a search result when a withdrawal matches the original record. Omission and network errors alone do not remove results.
