---
title: Registry API
---

queria.io and static registries share an [HTTPS read protocol](/spec/registry). Listings reflect the deployed state of `main` and exclude pending releases. [Publishing](/guides/registry) depends on the registry. The protocol defines no common write API.

| Operation | First document to read |
| --- | --- |
| Browse or harvest the catalog | Root dataset listing |
| `fdl install example/coffee_shop@1.0.0` | Version listing for `example/coffee_shop` |
| Regular `fdl update` | Original version listing recorded for each eligible dependency |
| Read a fixed URL or locked reference | Release descriptor, skipping both listings |

Both listings follow the Data Package 2.0 [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/). Use UTF-8 JSON and reject duplicate keys.

## GET /datapackage.json

Each resource normally points to a same-origin version listing. The resource `name` is unique within the listing. Resolve dataset names using `fdl:handle` and `fdl:name`.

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
      "hash": "sha256:fa3060a1e212c091b390662bd03855867149bf5dfae060847341b2f33710f949",
      "fdl:handle": "example",
      "fdl:publisher": "https://registry.example.org/publishers/p42",
      "fdl:name": "coffee_shop"
    }
  ]
}
```

Each `hash` covers the JSON bytes after HTTP decompression and before parsing. Use `sha256:` followed by 64 lowercase hexadecimal digits. The value above covers the version listing below, including whitespace and the final LF.

Large listings can link to same-origin child catalogs. Each child reference contains only `name`, `profile` (`data-package`), `format` (`json`), `path` and `hash`. The absence of all three fields `fdl:handle`, `fdl:name` and `fdl:publisher` identifies a child catalog. Reject partial sets of these fields, cycles and duplicates.

## GET /HANDLE/NAME/datapackage.json

Named lookups skip the root. Both `example/coffee_shop` and `example/coffee_shop@1.0.0` use the request below. The URL never includes `@1.0.0`.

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
      "hash": "sha256:132edecaa71fdbdcbbe10569ca2b22478dbb33620ef236d36d975a789e5a3e07",
      "fdl:handle": "example",
      "fdl:publisher": "https://registry.example.org/publishers/p42",
      "fdl:name": "coffee_shop",
      "fdl:version": "1.0.0",
      "fdl:default": true
    }
  ]
}
```

Every entry must match the handle and dataset name in the URL and share the same permanent `fdl:publisher` ID under the registry origin. Reject duplicate versions.

- With `@1.0.0`, match `fdl:version` exactly.
- For unversioned installs, [regular updates](/reference/cli#fdl-update) and [direct DuckDB attachments](/integrations/duckdb) without a version, select the single active entry with `fdl:default` set to `true`.

Both `fdl:default` and `fdl:withdrawn` default to `false`. Stop if there is no unique match or the selected release is withdrawn (`fdl:withdrawn` is `true`). Never fall back to another version or registry.

## Resolve a release

Resolve the selected `path` relative to the version listing URL. The example below uses a relative path. If the entry supplies an absolute HTTPS URL, use it directly.

```text
GET /example/coffee_shop/versions/1.0.0/datapackage.json HTTP/1.1
Host: registry.example.org
```

Reject signed URLs and URLs containing credentials. Never forward registry credentials to another origin.

Verify the [release descriptor](/spec/) against the listed digest, name and version. The example digest comes from the [sample descriptor](/examples/coffee_shop/1.0.0/datapackage.json). On installation, verify all dependencies before recording the publisher ID, name, version, resolved URL and digest in [datapackage.lock](/spec/lock).

## Harvesting

Start at the root of an administrator-approved registry. Verify all references on the first run. On later runs, reuse a verified entry and its descendants only if the verification record still exists and the same entry’s resolved URL, kind, identity and digest all match.

For new or changed entries, check identities across listings, verify digests and confirm release readability. Update the search index and sync state together after verification. On failure, keep the previous state and retry from the root. Attribute results to their source and exclude harvested entries from your own listing.

When adding or withdrawing a release or changing the default, update the version listing and propagate digests up the catalog tree. [Switch the entire deployment](/spec/registry) after verifying the new root and its contents. To withdraw a release, retain its identity, path and digest and set `fdl:withdrawn` to `true`. Apply only withdrawals matching the original record. Omission and network failures alone never remove results.
