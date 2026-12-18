---
title: Registry API
---

Both queria.io and static registries use the Data Package 2.0 [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/) for two listings. The [Registry Protocol](/spec/registry) defines which file to read for each operation.

## GET /datapackage.json

First publication creates the root listing for browsing and harvesting. Each resource normally points directly to a dataset’s version listing through `path`. Its `name` is a unique local alias.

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
      "hash": "sha256:1cd506d842c3e5c834dbe08503045aca3077910fa91edc80cf09e6b5a2a76abe",
      "fdl:handle": "example",
      "fdl:publisher": "https://registry.example.org/publishers/p42",
      "fdl:name": "coffee_shop"
    }
  ]
}
```

Every reference requires a `hash`. Prefix the SHA-256 of the original JSON bytes with `sha256:`. The digest above covers the version listing below, including its final LF.

Large listings can link to same-origin child catalogs. Each child reference contains only `name`, `profile` (`data-package`), `format` (`json`), `path` and `hash`. The absence of all three fields `fdl:handle`, `fdl:name` and `fdl:publisher` identifies a child catalog. Reject partial sets of these fields, cycles and duplicates.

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

Start at the root of an administrator-approved FDL registry. On the first run, follow all references and verify their digests. On subsequent runs, read the root again. Reuse a verified entry and its descendants only when the same entry’s resolved URL, identity and digest all match the verified values. Fetch changed references again and reject updates with a digest mismatch.

Each addition or withdrawal changes the version listing. The publisher updates the digest in each parent catalog in turn and publishes the root last.

Match the publisher ID, name and handle across both listings. Verify the descriptor, table references and readability. Attribute search results to their source. Exclude harvested entries from your own listing.

On withdrawal, retain the release information in the version listing and set `fdl:withdrawn` to `true`. Remove a search result when a withdrawal matches the original record. Omission and network errors alone do not remove results.
