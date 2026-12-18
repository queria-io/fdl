---
title: Registry Protocol
---

Version 1 defines HTTPS operations for publishing static databases, resolving exact versions and harvesting releases across FDL registries.

## Release identity

`@HANDLE/NAME@VERSION` selects one release at the configured registry origin. The handle without `@` matches `^[a-z0-9_][a-z0-9_-]*$`. Apply the [dataset rules](/reference/project) to the name and version. Compare strings exactly. Do not infer a latest version.

Assign each publisher a permanent ID unique to the registry. Encode `publisher` as the HTTPS origin followed by `/publishers/` and an opaque ID matching `^[A-Za-z0-9_-]+$`. Never recycle IDs or reassign an existing release to another publisher. Store the entire value in the [lockfile](/spec/lock).

## Publish and resolve

`/v1/datasets/{handle}/{name}/versions/{version}`

Use the handle without `@`. Each placeholder is one path segment. Use UTF-8 JSON objects with unique keys. See the [HTTP examples](/reference/registry-api).

Stage the [tagged release](/spec/) in storage managed by the registry. Transfer mechanisms are service-specific. PUT accepts only a `datapackage.json` in that storage. Follow each table’s Iceberg metadata and verify that readers with the intended access can read the required data and deletes. Fail without publishing if validation fails.

1. PUT requires an authorized publisher and two fields, `descriptor` (immutable HTTPS URL) and `hash` (SHA-256 of the exact descriptor bytes in [dataset notation](/spec/)). Verify the digest, descriptor, references and agreement with the requested name and version before registration. Reject embedded credentials and signed URLs. Public registries reject nonpublic destinations. Private registries may also verify internal hosts explicitly allowed by their administrator. Never forward registry credentials to a data host.
2. Create the record and its catalog entry atomically (201). Return the same record for identical retries (200). Reject conflicting writes (409), including concurrent writes. GET returns the stored record (200). Successful responses contain `publisher`, `name`, `version`, `descriptor` and `hash`.
3. Clients check publisher origin, name, version and descriptor digest before accepting a result. Resolve the complete dependency graph before replacing a lock. Unknown (404) or withdrawn (410) releases fail resolution. Never replace a withdrawn release or fall back to another registry.

## Optional default release

`GET /v1/datasets/{handle}/{name}/default`

A registry may designate one existing release for unversioned DuckDB attachments. Return the same record as exact lookup, including its concrete version. Resolve once at attach time. Reject missing or withdrawn defaults. Never infer a version by sorting labels or retry a failed exact lookup through this endpoint. Changing the default cannot change an open attachment or a lockfile.

## Harvesting between registries

`GET /v1/datasets`

An FDL registry that supports harvesting returns a JSON object with two arrays. Each item is an exact GET record with an additional `handle` field (without the leading `@`).

- `releases` lists all public releases published here. Exclude private and harvested entries.
- `withdrawn` retains the original records of withdrawn public releases. Never reuse their versions.

Harvest only from administrator-approved FDL registries. Match each entry against the source’s exact GET and verify publisher origin, descriptor digest, table references and readability. Index verified entries for search with their source registry. Keep them out of the receiving registry’s local namespace.

Remove a result when its withdrawal matches the stored record and the source confirms it with HTTP 410. Omission, network errors and failed validation leave existing records intact.
