---
title: Dataset packages
description: FDL Package 0.1 defines a portable release, SQL names, fixed dependencies and safe publication.
---

## FDL Package 0.1

This specification defines an optional distribution profile. It sets requirements for implementations claiming Package 0.1 support. It does not imply support in a particular CLI or SDK release. The [FDL storage format](/spec) has its own version and remains unchanged.

One release binds the tables, views, documentation, assets and dependencies that a publisher intends readers to use together. A reader can open a directory or an HTTPS URL without a registry. Authors may use SQL, dbt or other build tools. Readers must never need the build environment.

## Descriptor

Use [Data Package 2.0](https://datapackage.org/standard/data-package/) with embedded [Data Resources](https://datapackage.org/standard/data-resource/). Put `datapackage.json` at the release root. A single table needs only the descriptor and a Parquet file. Here the release number is illustrative.

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "zipcode",
  "version": "1.0.0",
  "resources": [{
    "name": "addresses.postal_codes",
    "type": "table",
    "format": "parquet",
    "path": "data.parquet",
    "bytes": 2761284,
    "hash": "sha256:b0728f509b32ca8a852a42c6e7993a26808b9a742cb441dec31c5127adb8e923"
  }]
}
```

- The caller selects this profile explicitly or through a trusted release record. An ordinary Data Package does not opt in by containing dots in names. JSON documents must use UTF-8 without a BOM and must have unique object keys.
- A release requires `name`, `version` and a nonempty `resources` array. A local authoring example may omit `version` and cannot be pinned as a release. Preserve descriptions, source attribution and license scope when available. Do not infer a license or a primary key.
- A publisher identifier is a nonempty, case-sensitive string scoped by its authority. The resolver must supply an unambiguous qualified identifier. Compare publisher, package name and version as separate exact strings. A version is a nonempty immutable label, with no implicit sorting or range matching. Never interpolate these strings into paths or SQL.
- Every resource needs a unique `name`, one `path` string and a `hash` of the file. Every digest in this profile is `sha256:` followed by 64 lower-case hexadecimal digits over the exact file bytes before parsing, after HTTP content decoding. Check `bytes` when present. Do not normalize JSON before hashing.
- Resolve relative paths against the containing descriptor. Reject escapes from its root, including through decoding or symlinks. Remote absolute locations must use HTTPS. Reject filesystem absolute paths, credentials, temporary signed links and mutable refs. Apply access and origin policy to redirects too. Credentials belong to the transport.
- Unrecognized descriptive properties may be ignored. The optional package property `fdlPackage` is a closed object with required `profile` equal to `"0.1"` and optional `dependencies` and `views` maps. Missing maps are empty. Reject unknown profile versions, unknown keys inside this object and unsupported required semantics.

## SQL relations

The caller assigns a local alias. Aliases, schema names, relation names and dependency keys must match `^[a-z_][a-z0-9_]*$`. A table has `type: "table"`, `format: "parquet"` and exactly two such identifiers separated by one dot in `name`. Register it as `alias.schema.table`, quoting each component separately. Refuse collisions before exposing any relation. For the example, bind `zipcode` and run:

```sql
SELECT postal_code, city, town
FROM zipcode.addresses.postal_codes
WHERE postal_code LIKE '00%';
```

Use the Parquet schema, including column order and nullability. Preserve values, nulls, duplicate rows and leading zeros. Row order requires an explicit sort. Check any embedded [Table Schema](https://datapackage.org/standard/table-schema/) against the file. Its `schema` describes columns, never an SQL namespace. Strings map to strings, integers to integral values without narrowing, booleans to booleans. Reject contradictory declarations and unsupported conversions. Do not trim strings or reinterpret stored empty strings as null.

A resource without `type` is an opaque asset. It does not create a table. A search index may be such an asset. Only use it with its declared release and matching table content. Index formats and ranking are outside this profile.

Readers must support single-file Parquet tables. Other table encodings require an agreed extension and must fail explicitly when unsupported. An extension for a catalog must fix the catalog metadata and table snapshot, including schema and delete semantics. Listing Parquet files alone cannot establish the visible rows. A writer may reuse immutable objects without copying them.

## Dependencies and views

A pin is an object with exactly five string fields: `publisher`, `name`, `version`, `url` and `hash`. The URL locates a fixed descriptor. Relative locations in a published dependency are resolved from the declaring descriptor. The hash covers the descriptor itself. The publisher identity comes from a trusted binding, never from the hash alone.

The following is the value of `fdlPackage` in a package with a local `main.fares` table. The URL and digest illustrate the wire format.

```json
{
  "profile": "0.1",
  "dependencies": {
    "transit": {
      "publisher": "example.org/city",
      "name": "transit",
      "version": "1.0.0",
      "url": "https://example.org/transit/1.0.0/datapackage.json",
      "hash": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    }
  },
  "views": {
    "main.prices": {
      "dialect": "duckdb",
      "sql": "SELECT f.price, r.name FROM main.fares f JOIN transit.main.routes r ON f.route_id = r.id"
    }
  }
}
```

Keys in `dependencies` are local aliases for direct pins. Each dependency in turn supplies its own pins. A view key follows the table naming rule. Its value has exactly the two string fields shown. Resolve two-part relations locally and three-part relations through that package's direct aliases. Bind in dependency order. Reject cycles, missing relations and ambiguous names. Never fall back to ambient catalogs. A view-capable reader must restrict evaluation to read-only queries over these bindings. Reject untrusted execution, external scans, side effects and unsupported dialects. A reader unable to enforce these rules must refuse the view.

## Resolution and lock

1. Resolve a root alias to a pin from a registry, local mapping or explicit descriptor location. For first use of a bare location, the caller supplies publisher context and must explicitly trust the initial digest or provide an expected one.
2. Check the descriptor hash before using its contents. Match its name and version to the pin. Visit all direct and transitive dependencies. Reject cycles and two hashes for the same release identity. Different versions need distinct bindings. Resolve the complete graph before exposing it.
3. Store the consumer's lock in `datapackage.lock` beside the consuming project descriptor. The JSON object has `profile` equal to `"0.1"`, `roots` mapping aliases to pins and `packages` containing one pin per distinct reachable identity, including roots. Store resolved absolute HTTPS URLs or paths relative to the lock directory. The pinned descriptors supply the edges. Require exact agreement on identities and hashes. Array order has no meaning.
4. Reopening uses the lock. A different location may serve identical verified content. Only an explicit update may replace selected roots and their closure. Validate the new graph before atomically replacing the lock. Leave unaffected roots fixed. A failed update must leave the previous lock usable.
5. Metadata installation need not download table data. Offline preparation must fetch and verify the full selected closure including assets. Offline reads must fail on missing objects. A lock cannot ensure remote retention or detect a later withdrawal while disconnected.

## Publication and lifecycle

An FDL [version ID](/spec/versions) identifies a metadata commit. A branch moves between commits. A table snapshot is internal to its table format. A package release may select one fixed commit without reusing its ID as the release label.

1. Stage immutable resources and pinned dependencies, verify all references, then write the immutable descriptor. Reserve the release identity with a create-if-absent operation. Retrying identical content is safe. Refuse different bytes under the same identity.
2. Move any discovery pointer last with a conditional write against its previous value. A conflict requires re-reading the pointer. Readers resolve once per session. An interruption before the switch must leave the previous selection intact. Roll back by conditionally selecting a retained release. Do not rewrite history.
3. Protect the reachable files of retained releases from cleanup, including files shared across compaction. When reusing FDL storage, keep the source version live under the existing [retention rules](/spec/data-files). If protection is unavailable, use separately retained objects. An external lock is invisible to storage GC. Withdrawal takes precedence over retention.
4. Existing stores still open through [the storage reader](/spec/reading). A package must not replace `fdl.json`, alter `version.json` or add files to a frozen version. Publish the package under a separate root. Honor expiry and withdrawal for linked versions. Independently exported copies require their own withdrawal process.

## Exporting an existing store

Follow the [source layout](/spec/layout) when reading a store. Before resolving any source data file path, the exporter must reject absolute paths and paths with empty, `.` or `..` segments. Check the original path before normalization. In `tables.json`, resolve file paths under the dataset's `tables/`, never against the package descriptor. Apply the source reader's data path override at a mirror. Require explicit mappings for identifiers outside this profile. Never silently rename a relation.

Export the logical snapshot, including empty tables, defaults for added columns, field IDs across renames and delete files. Materialize the visible rows if necessary. Refuse a lossy export. Resolve all dependencies at export time and record pins. Package readers must never use the [storage reader's fallback](/spec/reading) to `HEAD` for missing, expired or withdrawn dependencies.

## Conformance

A reader must distinguish invalid input, unsupported features, unresolved names, access denial, missing objects, known expiry, known withdrawal and integrity failures when evidence permits. A writer must distinguish a concurrent update from an invalid release. Never substitute an empty result or another version on failure. Report descriptor verification separately from file verification. Range reads alone do not verify a whole-file digest.

| Test | Required result |
| --- | --- |
| Move the example directory and change its alias | The same rows remain accessible. Keep every town sharing a postal code. |
| Change one byte in a descriptor or fully downloaded file | Reject the mismatch before using the verified object. |
| Correct routes while reusing stops in a second transit release | A locked consumer still sees the original pair. Updating a consumer root cannot silently rebind a published view. |
| Drop a dependency, introduce a cycle or alias collision | Fail before registration. Preserve the previous lock. |
| Interrupt publication, race two writers, then roll back | No mixed release. Only one conditional switch succeeds against the same prior value. |
| Reorganize files and run cleanup | Retained releases still open. A known withdrawn version cannot be reopened from the origin. |

Registry APIs, CLI syntax, build scripts, search engines and user interfaces are outside this specification.
