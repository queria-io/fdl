---
title: Registry API
---

This API registers individual releases. [Catalog sync in Queria](/integrations/queria) is a service extension. The PUT below does not accept `catalog.jsonld`.

These [protocol](/spec/registry) examples use a fictional registry. Replace the example digest with the SHA-256 of the exact descriptor bytes. Requests and successful responses with bodies use `application/json`.

## PUT

Authenticate with the registry and submit the reference. The registry assigns the publisher ID.

```text
PUT /v1/datasets/example/coffee_shop/versions/1.0.0 HTTP/1.1
Host: registry.example.org
Authorization: Bearer <token>
Content-Type: application/json

{
  "descriptor": "https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json",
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
  "descriptor": "https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json",
  "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
}
```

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
