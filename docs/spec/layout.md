---
title: Iceberg and the host layout
description: The FDL index, immutable descriptors, Iceberg v3 tables and writer records.
---

A host is a prefix of an object-storage bucket or a directory served over HTTP. This page defines the files under a host root.

Publishers can use DuckLake tables or import CSV, JSON or Parquet directly with `fdl add`. The FDL CLI packages tables and descriptions, freezes their contents with `fdl commit`, uploads them with `fdl push` and publishes a version with `fdl publish`. Readers cannot modify published versions.

See the [registry protocol](/spec/registry) for name resolution and the [package specification](/spec/package) for the contents of a commit manifest.

| Path | Contents |
| --- | --- |
| `datapackage.json` | FDL version index |
| `datapackage-<commit>.json` | Immutable FDL manifest |
| `releases/<version>.json` | Immutable publication record for one version |
| `releases/<version>.expired.json` | Record written when a version's data is expired |
| `commits/<commit>/recovery.json` | Required writer recovery record |
| `commits/<commit>.db` | A copy of the DuckLake catalog, if the dataset has one |
| `commits/legacy.json` | Recovery checkpoint on migrated hosts only |
| `commits/ID` | Reserved package name and ID |
| `commits/HEAD` | The commit whose DuckLake catalog was pushed last |
| `catalog/<commit>/<schema>.<table>/metadata/` | Iceberg v3 metadata of one table |
| `rest/<commit>/v1/…` | Static REST responses for readers of one pinned commit |
| `tables/…` | Parquet data files |
| `assets/<SHA-256>` | Named files, documents, guides and files indexed by `fdl.resources` |
| `profiles/<SHA-256>.json` | Optional table statistics and sample rows |

`<commit>` is a UUIDv7. A version number such as `1.2.0` is a SemVer label that the version list assigns to a commit.

Use the [migration command](/reference/cli) to keep an existing URL and ID. The following example shows a new package.

A release cannot be both withdrawn and expired. If the index or deletion checkpoint indicates expiration but `releases/<version>.expired.json` is missing, `fdl host repair` stops without rewriting the index. Restore the record from a trusted backup.

## The version list

The version index borrows properties from the [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/). Each resource points to one FDL manifest.

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/catalog.json",
  "profile": "data-package-catalog",
  "id": "019a3c4e-7b2a-7000-8000-000000000001",
  "name": "shop",
  "resources": [
    {
      "name": "1.0.0",
      "profile": "data-package",
      "format": "json",
      "mediatype": "application/json",
      "path": "datapackage-<commit>.json",
      "hash": "sha256:<SHA-256 of the manifest>",
      "fdl:commit": "<commit>",
      "fdl:published": "2026-12-25T01:20:00Z"
    }
  ]
}
```

- Both `$schema` and `profile: "data-package-catalog"` are required.
- The root `id` and `name` must match the manifest. The highest active SemVer in `resources[].name` is the latest version.
- Follow `path`, verify the manifest bytes against `hash` and check `fdl:commit` before combining metadata and tables.
- `fdl:published` records the publication time. Author and message belong to the commit manifest.
- An expired version retains its number and `fdl:expired` UTC timestamp (`YYYY-MM-DDTHH:mm:ssZ`). Its hash is removed. Reject an explicit request for it.

## Migrated release histories

For example, keep the four entries for `1.0.0`, `1.1.0`, `1.2.0` and `1.2.1` intact and in order at the same URL and append `2.0.0`. The first modern release is the next `x.0.0` above the highest major ever used, including withdrawals and expirations. A historical `2.x` requires `3.0.0`. Subsequent numbers increase strictly. Numbers and commits cannot repeat.

- Identify historical entries by the presence of `fdl:version`. This gives their version and must equal `name` when present. They form a prefix. Modern entries use only `name` for the version.
- A historical `path` is either `commits/<commit>.json` or `datapackage-<commit>.json`. Check active descriptors against their SHA-256, name, commit and registered ID. Historical descriptors may use `fdl:id`. Both IDs must agree if present. Historical tables require an `fdl:files` array. Preserve descriptors, fixed REST responses, data and attachments.
- A historical `fdl:withdrawn` contains a nonempty reason. Skip withdrawn and expired releases. A legacy-only index may lack `id` and `$schema`. Fill these in after verifying the registered ID against all active descriptors. Migration requires at least one active release.
- Check historical publication, withdrawal and expiration records against the index. Historical versions need neither `previous` nor `recovery.json`. Save the original index, its SHA-256, registered ID, first modern commit and its descriptor SHA-256 in `commits/legacy.json`. Keep this checkpoint and `commits/ID` for recovery.
- Prepare the complete snapshot and any fixed REST responses before reserving the number in `releases/2.0.0.json`. The first modern record points to the highest historical number in `previous`. Update `datapackage.json` last, conditional on the original index remaining unchanged.

## Caching and immutability

Revalidate these pointers on each read.

- `datapackage.json` (`no-cache`)
- `commits/HEAD` (`no-cache`)

Use long cache lifetimes for immutable commit manifests, pinned REST responses, metadata and data files. Expiration cannot recall cached copies.

## Publication records

The writer conditionally creates `releases/<version>.json` before updating the index. It contains the release entry and, after the first release, `previous` with the preceding version number. Writers check this chain without listing objects. Expiration first records a UTC timestamp in `releases/<version>.expired.json`, then updates the index. Keep these immutable records. `fdl host repair` verifies them against the identity reservation and active manifests and rebuilds the index. It never creates records from index entries.

`fdl host expire` protects files referenced by retained releases and unpublished pushed commits. After shared-file cleanup and before catalog and descriptor removal, it records the commit ID, version and descriptor hash in `expiration/<commit>.json`. Resume checks this record. Without the record, missing required descriptors or Iceberg metadata stop deletion.

The first push conditionally creates `commits/ID` with the JSON properties `name` and `id`. A destination cannot change identity. Release numbers retain their commit assignments after expiration. Preserve this record and the release history. A registry must also reserve retired names across storage deletion and ownership transfers.

`fdl push`, `fdl publish`, `fdl host repair` and `fdl host expire --yes` use `.fdl-publish.lock` to serialize host writes. Local hosts use a temporary file. S3 hosts record a UUID (`owner`), acquisition time (`acquiredAt`) and origin (`source`) in JSON. Writers update `heartbeat` about every 10 seconds and set `owner` to `null` with a conditional PUT on release. See [Publishing](/publishing/hosts) for crash recovery.

## Iceberg metadata and static REST catalog

Resolve `latest` once with `fdl url` or the version list. Connect to `<url>/rest/<commit>` for all tables in that release. Each package with tables has one fixed Iceberg REST catalog per commit. Packages without tables have none.

FDL writes **Apache Iceberg Format Version 3** for every table:

- Table metadata lives at `catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json`.
- Data files are named by their full reader URL under the host's `url`.
- Deleted rows from DuckLake become Iceberg v3 deletion vectors in a Puffin file (`data/deletes.puffin`).
- Top-level geometry columns are published as Iceberg v3 `geometry` with CRS preserved from the Parquet footer.
- On local filesystems (including static folders deployed to GitHub Pages), directory listings cannot share a path with a subdirectory, so listings are written as `index.html` inside each directory (for example `namespaces/index.html`). The HTTP server must serve `index.html` for directory paths.

### Reading tables through the catalog

An Iceberg v3 client can read a published table given the catalog URL and the table name. For example, to read `main.sales` at a fixed commit, connect to `<host>/rest/<commit>`. The client reads `v1/config` and loads `v1/namespaces/main/tables/sales` under that URL. Neither request requires a Data Package file.

Readers pin the commit as follows.

1. Select an active version and use its `fdl:commit` for all tables via `rest/<commit>`.
2. Use the schema and current snapshot in the table response. Follow the snapshot's manifest list and manifests to locate data and deletes. Match columns by Iceberg field ID and apply deletion vectors before returning rows.
3. Report missing or unsupported Iceberg metadata. Never fall back to a resource's `path` or `fdl:files`, or switch to a different commit.

The commit manifest provides package information such as licenses, sources and descriptions. Fetch it when that information is needed. Its file list plays no part in the table read.

## Data files

Data files are immutable and shared across versions. Tables imported with `fdl add` are stored under `tables/`. DuckLake datasets keep their data files under the relative prefix configured in `fdl config ducklake --path`.

## What the host must do

- **Reading**: Serve files under the reader URL over HTTP(S) with `GET` and byte-range (`Range`) requests. For browser-based readers (such as Icebird or DuckDB-Wasm), the host must also send CORS headers allowing `GET`, `HEAD`, `Range`, and exposing `Content-Length` / `Content-Range` / `Accept-Ranges`.
- **Authentication (optional)**: Private or enterprise hosts may place an authentication proxy or gateway in front of the same static file layout (see [Credentials](/spec/credentials)).
- **Writing**: Read, write and conditional PUT (`If-None-Match` / `If-Match`). `fdl push` and `fdl publish` do not list files, but Amazon S3 answers 403 instead of 404 for a missing file without list access. `fdl host repair` and `fdl host expire` need list access; delete access is required for `fdl host expire`.

## Forward compatibility

Ignore unknown optional properties. Omit `fdl:version`, `fdl:catalog` and `fdl:withdrawn` on new entries. Reject `fdl:expiring` anywhere in the index.

## Offer an optional pinned DuckLake catalog

On the first push or publish, `--ducklake` builds `catalog/<commit>/metadata.db` before the public descriptor. Copy the current snapshot into the extension’s standard schema, omitting writer settings and commit messages. Share data Parquet with Iceberg and retain DuckLake delete files through existing recovery references. Compare SQL definitions in writer catalogs and treat definition-only edits as patches. A diff against an arbitrary URL never opens recovery databases. Expire the database with its pinned catalog.
