---
title: Layout
description: The FDL index, immutable descriptors, Iceberg v3 tables and writer records.
---

A host is a prefix of an object-storage bucket or a directory served over HTTP. This page defines the files under a host root.

Publishers can use DuckLake tables or import CSV, JSON or Parquet directly with `fdl add`. The FDL CLI packages tables and descriptions, freezes their contents with `fdl commit`, uploads them with `fdl push` and publishes a version with `fdl publish`. Readers cannot modify published versions.

For registry base `https://example.org/packages/`, the package `city/sales` has the public root `https://example.org/packages/city/sales/`. Choose any storage bucket and prefix. A static host or gateway preserves paths relative to this root and supports index reads and byte ranges. No registry search API is required. Reader URLs exclude credentials, queries, fragments, whitespace, backslashes, dot segments and encoded path separators.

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
| `assets/<SHA-256>` | Named files, documents, guides and files referenced by asset columns |
| `profiles/<SHA-256>.json` | Optional table statistics and sample rows |

`<commit>` is a UUIDv7. A version number such as `1.2.0` is a SemVer label that the version list assigns to a commit.

Use the [migration command](/reference/cli) to keep an existing URL and ID. The following example shows a new package.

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

`fdl push`, `fdl publish`, `fdl host repair` and `fdl host expire --yes` use `.fdl-publish.lock` to serialize host writes. Local hosts use a temporary file. S3 hosts record a UUID (`owner`), acquisition time (`acquiredAt`) and origin (`source`) in JSON. Writers update `heartbeat` about every 10 seconds and set `owner` to `null` with a conditional PUT on release. See [Publishing](/guides/publishing) for crash recovery.

## Commit manifests

The commit manifest sits at the host root. Resolve relative paths for documents and assets from this root.

A commit manifest conforms to `https://fdl.queria.io/schemas/v2/manifest.json`. It uses Data Package properties. Table resources omit both `path` and `data`, so the manifest does not claim full Data Package 2.0 compliance. Standard properties (`id`, `name`, `title`, `description`, `keywords`, `languages`, `homepage`, `created`, `licenses`, `sources`, `contributors`, `resources`) carry the dataset's primary metadata; FDL-specific extensions use `fdl:` + lowerCamelCase (see [Metadata and export](/spec/metadata)).

### Table resources

- Every table resource has `type: "table"`, `format: "parquet"`, `mediatype: "application/vnd.apache.parquet"`, and `schema`. A resource without `type: "table"` is not a table.
- `name` is **always fully qualified** as `<schema>.<table>` (for example `main.sales`), including tables imported into `main` via `fdl add`.
- New commits omit `path` and `fdl:files` on tables. Read files, columns, deleted rows and statistics from Iceberg. Version entries and documents keep their paths.
Iceberg stores field IDs, the last assigned ID, exact types and nested fields. Readers use the fixed REST catalog to recover the physical schema. The manifest retains logical field names, general types, descriptions and keys. A table-free package needs no Iceberg lookup.

Writers require `commits/<commit>/recovery.json`. It contains `commit` and, when needed, `catalog` (saved DuckLake database), `parent`, `base`, `files` (original relative paths) and `deletes` (DuckLake delete sources). This record falls outside the manifest hash. Restore only from trusted storage. Package readers need no access to writer records.

### Keys in the commit manifest

Table constraints follow Table Schema 2.0 under `schema`:

- `schema.primaryKey`: array of column names (rejects nulls and duplicates)
- `schema.uniqueKeys`: array of column-name arrays (rows with any null key component are skipped)
- `schema.foreignKeys`: array of `{ "fields": [...], "reference": { "resource"?: "<schema>.<table>", "fields": [...] } }` (omit `resource` for a self-reference; referenced columns must form a primary or unique key; non-null keys must match a target row)

`fdl:unchecked` lists any constraint kinds (`primary_key`, `unique_keys`, `foreign_keys`) that could not be verified at commit time. An empty array means all declared keys were checked and passed.

### Named file resources

Look up a [named file](/guides/publishing#named-files) by `name` and resolve its `path` relative to the package root. Identical files share one object.

```json
{
  "name": "financials",
  "path": "assets/<SHA-256>",
  "bytes": 2048,
  "hash": "sha256:<SHA-256>",
  "format": "yaml",
  "mediatype": "application/yaml"
}
```

### Document and asset resources

Guides and row-referenced files also use `assets/<SHA-256>`. A guide uses its original path as its name.

```json
{
  "name": "README.md",
  "path": "assets/<SHA-256 of the content>",
  "bytes": 7,
  "hash": "sha256:<SHA-256 of the content>",
  "mediatype": "text/markdown",
  "fdl:about": [""],
  "fdl:role": "guide"
}
```

- `fdl:about` lists the schemas and tables (`<schema>.<table>`) that the document describes, with `""` for the dataset.
- `fdl:role` is `guide`, `image` or `asset`.
- A translation of a guide has `fdl:translationOf` and `fdl:language` (BCP 47) instead of `fdl:about` and `fdl:role`. The source guide's language is `languages[0]`.

### Commit-level properties

| Property | Content |
| --- | --- |
| `id` | Permanent UUID of the dataset |
| `fdl:commit` | UUIDv7 of this commit |
| `created`, `fdl:author`, `fdl:message` | Timestamp, author and message of the commit |
| `fdl:gitHead` | Checked-out Git commit hash, if any |
| `fdl:restored` | Commit whose content was restored, if any |
| `dependencies` | Locked versions of upstream datasets used to build the data |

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

## Version paths on a gateway

A gateway in front of a host may accept a version as one path segment that starts with `@`. Static hosts do not need this: readers resolve the version from `datapackage.json` and use the commit paths.

| Path under the dataset URL | Served from |
| --- | --- |
| `@1.2.0/datapackage.json` | The manifest at the `path` of the version list entry, normally `datapackage-<commit>.json` |
| `@1.2.0/iceberg/…` | `rest/<commit>/…` |
| `@1.2.0/` and a relative path from the manifest, such as `tables/…`, `assets/…`, `profiles/…` or `commits/<commit>.db` | The same path without the version segment |

- The segment is `@` and a complete version number, `@` and a major version such as `@1` for the newest 1.x release, or `@latest`. The gateway finds the commit in the version list and ignores withdrawn and expired versions. Files are not copied for each version.
- `@1` and `@latest` can move to a newer version. For their `iceberg/v1/config`, the gateway sets `overrides.prefix` to the selected commit and serves `iceberg/v1/<commit>/…` below the same segment from `rest/v1/<commit>/…`. A client then reads one version even if another is published while it is connected.
- Below `@1` and `@latest`, responses for `datapackage.json` and for `iceberg/…` paths without a commit can change with each publication and need a short cache (for example `max-age=60`).
- A first path segment that starts with `@` is reserved for versions. Nothing under a host root uses such a name.
- Package names keep the version after the name, as in `owner/name@1.2.0`. The URL of the same version is `<dataset URL>/@1.2.0/`.

## Data files

Data files are immutable and shared across versions. Tables imported with `fdl add` are stored under `tables/`. DuckLake datasets keep their data files under the relative prefix configured in `fdl config ducklake --path`.

## What the host must do

- **Reading**: Serve files under the reader URL over HTTP(S) with `GET` and byte-range (`Range`) requests. For browser-based readers (such as Icebird or DuckDB-Wasm), the host must also send CORS headers allowing `GET`, `HEAD`, `Range`, and exposing `Content-Length` / `Content-Range` / `Accept-Ranges`.
- **Authentication (optional)**: Private or enterprise hosts may place an authentication proxy or gateway in front of the same static file layout (see [Credentials](/spec/credentials)).
- **Writing**: Read, write and conditional PUT (`If-None-Match` / `If-Match`). `fdl push` and `fdl publish` do not list files, but Amazon S3 answers 403 instead of 404 for a missing file without list access. `fdl host repair` and `fdl host expire` need list access; delete access is required for `fdl host expire`.

## Forward compatibility

Ignore unknown optional properties. Omit `fdl:version`, `fdl:catalog` and `fdl:withdrawn` on new entries. Reject `fdl:expiring` anywhere in the index.
