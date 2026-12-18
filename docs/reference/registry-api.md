---
title: Registry API
---

Both queria.io and static registries use the Data Package 2.0 [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/) for two listings. The [Registry Protocol](/spec/registry) defines which file to read for each operation.

## GET /datapackage.json

Use the root listing for browsing and harvesting. First publication creates this file. Each resource describes one dataset and has a unique local alias in `name`. Its `path` points to a mutable version listing, so the entry omits the digest and version.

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
      "name": "coffee-shop",
      "profile": "data-package",
      "format": "json",
      "path": "example/coffee_shop/datapackage.json",
      "fdl:handle": "example",
      "fdl:publisher": "https://registry.example.org/publishers/p42",
      "fdl:name": "coffee_shop"
    }
  ]
}
```

An optional top-level `fdl:next` gives a same-origin relative path to the next page. Reject loops and duplicate entries across pages.

## GET /HANDLE/NAME/datapackage.json

Named lookups read this version listing directly, skipping the root. Each resource describes one release. This example uses a placeholder digest.

```text
GET /example/coffee_shop/datapackage.json HTTP/1.1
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
      "path": "versions/1.0.0/datapackage.json",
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

The following steps resolve `@example/coffee_shop@1.0.0`.

1. In the version listing, match `fdl:handle` (without the leading `@`), `fdl:name` and `fdl:version`.
2. Verify the origin of the publisher ID in `fdl:publisher` and the digest format. Stop if the version is missing or `fdl:withdrawn` is `true`.
3. Fetch the immutable [release descriptor](/spec/) at `path`, a path relative to the listing or an HTTPS URL. Compare the SHA-256 of the retrieved bytes with `hash`. Verify the dataset name and version.

The optional fields `fdl:default` and `fdl:withdrawn` are booleans. An unversioned [DuckDB attachment](/integrations/duckdb) uses the single active release with `fdl:default` set to `true`. Direct immutable URLs and [locked references](/spec/lock) bypass both listings.

## Harvesting

Read every page of the dataset listing from an administrator-approved FDL registry. Check each version listing even when the root has not changed. Adding or withdrawing a version preserves the dataset’s entry in the root.

Match the publisher ID, name and handle across both listings. Verify the descriptor, table references and readability. Attribute search results to their source. Exclude harvested entries from your own listing.

On withdrawal, retain the release information in the version listing and set `fdl:withdrawn` to `true`. Remove a search result when a withdrawal matches the original record. Omission and network errors alone do not remove results.
