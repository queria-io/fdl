---
title: Registry API
---

`fdl publish @HANDLE/NAME` stages release files in registry-managed storage before sending PUT. The upload method depends on the service.

These [protocol](/spec/registry) examples use a fictional registry. Replace the example digest with the SHA-256 of the exact descriptor bytes. Requests and successful responses with bodies use `application/json`.

## PUT

Authenticate and submit the immutable URL and digest of the release descriptor. The registry accepts only URLs under its control, checks authorization and release files, assigns the publisher ID and lists the release in the catalog.

```text
PUT /v1/datasets/example/coffee_shop/versions/1.0.0 HTTP/1.1
Host: registry.example.org
Authorization: Bearer <token>
Content-Type: application/json

{
  "descriptor": "https://registry.example.org/data/coffee_shop/versions/1.0.0/datapackage.json",
  "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
}
```

## GET

```text
GET /v1/datasets/example/coffee_shop/versions/1.0.0 HTTP/1.1
Host: registry.example.org
```

Both methods return the same record on success.

```json
{
  "publisher": "https://registry.example.org/publishers/p42",
  "name": "coffee_shop",
  "version": "1.0.0",
  "descriptor": "https://registry.example.org/data/coffee_shop/versions/1.0.0/datapackage.json",
  "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
}
```

## Public release listing

```text
GET /v1/datasets HTTP/1.1
Host: registry.example.org
```

List all public releases from this registry in `releases` and withdrawals in `withdrawn`. Both arrays contain exact lookup records with an additional `handle`. Exclude entries harvested from other registries.

```json
{
  "releases": [
    {
      "handle": "example",
      "publisher": "https://registry.example.org/publishers/p42",
      "name": "coffee_shop",
      "version": "1.0.0",
      "descriptor": "https://registry.example.org/data/coffee_shop/versions/1.0.0/datapackage.json",
      "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
    }
  ],
  "withdrawn": []
}
```

Harvest only from FDL registries approved by the receiving administrator. Confirm each version by exact lookup at the source. Index verified metadata with its source origin for search only. Omission alone never signals withdrawal.

## Optional default lookup

For an unversioned [DuckDB attachment](/integrations/duckdb), the optional endpoint returns the same record with a concrete version. If unavailable, specify the version explicitly.

```text
GET /v1/datasets/example/coffee_shop/default HTTP/1.1
Host: registry.example.org
```

## Errors

| HTTP | Meaning |
| --- | --- |
| 400 | Invalid reference or failed validation |
| 401 / 403 | Authentication required or permission denied |
| 404 / 410 | Unknown or withdrawn release |
| 409 | Different content or URL for a registered version |

On a timeout, retry the same PUT or GET the record and compare both URL and digest before treating registration as successful.
