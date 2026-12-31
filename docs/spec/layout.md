---
title: Layout
description: The files that FDL writes to a host, their FDL descriptors and Iceberg v3 formats, and host requirements.
---

This page describes the layout under development. The released CLI 0.51.0 includes `fdl:files` and, where safe, `path` on tables for compatibility. Readers of either format should pin the commit and use Iceberg for table access.

A host is a prefix of an object-storage bucket or a directory served over HTTP. This page defines the files under a host root for FDL.

Publishers can use DuckLake tables or import CSV, JSON or Parquet directly with `fdl table add`. The FDL CLI packages tables and descriptions, freezes their contents with `fdl commit`, uploads them with `fdl push` and publishes a version with `fdl publish`. Readers cannot modify published versions.

| Path | Contents |
| --- | --- |
| `datapackage.json` | The version list (Data Package Catalog) |
| `datapackage-<commit>.json` | Immutable FDL commit manifest |
| `releases/<version>.json` | Immutable publication record for one version |
| `releases/<version>.expired.json` | Record written when a version's data is expired |
| `expiration/<commit>.json` | Records completion of shared-file cleanup during expiration |
| `commits/<commit>.db` | A copy of the DuckLake catalog, if the dataset has one |
| `commits/HEAD` | The commit whose DuckLake catalog was pushed last |
| `catalog/<commit>/<schema>.<table>/metadata/` | Iceberg v3 metadata of one table |
| `rest/v1/config` | Static Iceberg REST catalog entry pointing at the latest version |
| `rest/v1/<commit>/…` | Static REST responses for readers of the latest version |
| `rest/<commit>/v1/…` | Static REST responses for readers of one pinned commit |
| `tables/…` | Parquet data files |
| `assets/<SHA-256>` | Documents, guides and files referenced by asset columns |
| `profiles/<SHA-256>.json` | Statistical summary and sample rows of one table |

`<commit>` is a UUIDv7. A version number such as `1.2.0` is a SemVer label that the version list assigns to a commit.

FDL core does not generate a human-facing HTML page (such as a root `index.html`) at the host root. Static catalog websites and human-readable renderings are built separately from the normalized FDL manifests.

## The version list

`datapackage.json` at the host root is a [Data Package](https://datapackage.org/) following the [Data Catalog recipe](https://datapackage.org/recipes/data-catalog/). Readers start here to resolve a version number or range.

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
      "created": "2026-12-25T01:19:50Z",
      "fdl:version": "1.0.0",
      "fdl:commit": "<commit>",
      "fdl:catalog": "catalog/<commit>/",
      "fdl:published": "2026-12-25T01:20:00Z",
      "fdl:author": { "name": "Alice" }
    }
  ]
}
```

- Both `$schema` and `profile: "data-package-catalog"` are required.
- The latest version is the entry in `resources` with the highest SemVer `fdl:version` (excluding entries marked `fdl:expired` or `fdl:withdrawn`).
- Follow the version entry’s `path` to load the commit manifest.
- Each entry includes `created`, `fdl:author` and `fdl:published`, plus `fdl:message` if provided and `fdl:restored` for a restore.
- `fdl:expired` marks a version retired by `fdl expire`. Expiring a version deletes its Iceberg/REST metadata, the commit manifest referenced by the entry's `path`, and any data files, profiles, assets, and DuckLake catalog that are referenced by neither any remaining version nor any unpublished pushed commit. It also removes `hash` and `fdl:catalog` from the entry. Only the entry in `datapackage.json` (version number, timestamps, author, message, and `fdl:expired`) remains so expired version numbers are never reused. Readers treat entries with `fdl:expired` as unreadable versions.
- `fdl:withdrawn` is a read-only marker for compatibility with existing published version lists that contain withdrawn entries. Readers treat entries with `fdl:withdrawn` as unreadable versions (skipping them during version resolution and refusing to read their data); withdrawn entries may omit `hash`, `created`, `fdl:published`, and `fdl:catalog`. FDL does not write new `fdl:withdrawn` entries.

## Caching and immutability

Only three paths are mutated in place:

- `datapackage.json` (`no-cache`)
- `commits/HEAD` (`no-cache`)
- `rest/v1/config` (`max-age=60`)

Every other published object — including `datapackage-<commit>.json`, `releases/<version>.json`, `profiles/<SHA-256>.json`, `assets/<SHA-256>`, `tables/…`, `catalog/<commit>/…` and `rest/…/<commit>/…` — is **immutable** once written and may be cached aggressively (for example `max-age=31536000, immutable`). `fdl expire` deletes objects rather than overwriting them, removing the commit manifest at the entry's `path` last so an interrupted run can resume safely. To remove mistakenly published data from a host, publish a clean version without the data first and then run `fdl expire` on every affected version — any shared file that is still referenced by another remaining version or an unpublished pushed commit is kept and is not deleted while another version or pushed commit references it (copies already fetched by readers or external caches cannot be retracted).

## Publication records

`releases/<version>.json` holds the version list entry as originally published (metadata entry only, without row data or column bounds). A record never changes. `fdl expire` adds `releases/<version>.expired.json`. `fdl repair` rebuilds `datapackage.json` from `releases/`. Readers do not need these files.

`fdl expire` protects files referenced by retained releases and unpublished pushed commits. After shared-file cleanup and before catalog and descriptor removal, it records the commit ID, version and descriptor hash in `expiration/<commit>.json`. Resume checks this record. Without the record, missing required descriptors or Iceberg metadata stop deletion.

`fdl push`, `fdl publish`, `fdl repair` and `fdl expire --yes` use `.fdl-publish.lock` to serialize host writes. Local hosts use a temporary file. S3 hosts record a UUID (`owner`), acquisition time (`acquiredAt`) and origin (`source`) in JSON. Writers update `heartbeat` about every 10 seconds and set `owner` to `null` with a conditional PUT on release. See [Publishing](/guides/publishing) for crash recovery.

## Commit manifests

The host root contains `datapackage-<commit>.json`. It reuses Data Package properties. Tables resolve through Iceberg and lack the path or inline data required for full Data Package 2.0 compliance.

A commit manifest conforms to `https://fdl.queria.io/schemas/v2/manifest.json`. Standard properties (`id`, `name`, `title`, `description`, `keywords`, `languages`, `homepage`, `created`, `licenses`, `sources`, `contributors`, `resources`) carry the dataset's primary metadata. FDL-specific extensions use `fdl:` + lowerCamelCase (see [Metadata and export](/spec/metadata)).

### Table resources

The CLI follows the version entry even for older descriptors at `commits/<id>.json`. It reads legacy `fdl:files` entries for file names, metrics, hashes and delete sources. Existing descriptors remain immutable.

- Every table resource has `type: "table"`, `format: "parquet"`, `mediatype: "application/vnd.apache.parquet"`, and `schema`. A resource without `type: "table"` is not a table.
- `name` is **always fully qualified** as `<schema>.<table>` (for example `main.sales`), including tables imported into `main` via `fdl table add`.
- Table resources omit paths and file lists. In local and distributed commits, follow the Iceberg snapshot to its manifest list and manifests for data files, row counts and deletion vectors.
- Bounds and null counts in the manifests use Iceberg field IDs. Missing metrics cannot rule out a file. When narrowing temporal precision to microseconds, round lower bounds down and upper bounds up. For DECIMAL precision above 18, use Parquet bounds or known statistics for the same file.
- FDL uses Iceberg table properties `fdl.sha256.<key>` for data hashes and `fdl.delete-source.<key>` for source deletion files used by the builder. The key is the SHA-256 of the data file’s relative path. Readers apply Iceberg deletion vectors.
- When available, `fdl:profile` points to `profiles/<SHA-256>.json` with `path`, `bytes` and `hash`.

### Keys in the commit manifest

Table constraints follow Table Schema 2.0 under `schema`:

- `schema.primaryKey`: array of column names (rejects nulls and duplicates)
- `schema.uniqueKeys`: array of column-name arrays (rows with any null key component are skipped)
- `schema.foreignKeys`: array of `{ "fields": [...], "reference": { "resource"?: "<schema>.<table>", "fields": [...] } }` (omit `resource` for a self-reference; referenced columns must form a primary or unique key; non-null keys must match a target row)

`fdl:unchecked` lists any constraint kinds (`primary_key`, `unique_keys`, `foreign_keys`) that could not be verified at commit time. An empty array means all declared keys were checked and passed.

### Document and asset resources

A resource without `type: "table"` is a document or asset under `assets/<SHA-256>`:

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
| `fdl:parent` | Parent commit ID, if any |
| `created`, `fdl:author`, `fdl:message` | Timestamp, author and message of the commit |
| `fdl:gitHead` | Checked-out Git commit hash, if any |
| `fdl:restored` | Commit whose content was restored, if any |
| `fdl:base` | Commit from which the other part was taken for `--data-only` / `--meta-only` |
| `fdl:ducklakeCatalog` | Optional copy of the DuckLake catalog (`commits/<commit>.db`) |
| `fdl:dependencies` | Locked versions of upstream datasets used to build the data |
| `fdl:definitions` | Locked versions of datasets providing column entity definitions |

## Iceberg metadata and static REST catalog

The static Iceberg REST catalog is the one supported way to read tables. The commit manifest describes them and lists versions and dependencies.

FDL writes **Apache Iceberg Format Version 3** for every table:

- Table metadata lives at `catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json`.
- Data files are named by their full reader URL under the host's `url`.
- Deleted rows from DuckLake become Iceberg v3 deletion vectors in a Puffin file (`data/deletes.puffin`).
- Top-level geometry columns are published as Iceberg v3 `geometry` with CRS preserved from the Parquet footer.
- `fdl push` writes read-only static Iceberg REST catalog responses under both `rest/<commit>/v1/` (pinned commit) and `rest/v1/<commit>/` (latest alias). `fdl publish` updates `rest/v1/config` with `overrides.prefix = "<commit>"`.
- On local filesystems (including static folders deployed to GitHub Pages), directory listings cannot share a path with a subdirectory, so listings are written as `index.html` inside each directory (for example `namespaces/index.html`). The HTTP server must serve `index.html` for directory paths.

### Reading tables through the catalog

An Iceberg v3 client can read a published table given the catalog URL and the table name. For example, to read `main.sales` at a fixed commit, connect to `<host>/rest/<commit>`. The client reads `v1/config` and loads `v1/namespaces/main/tables/sales` under that URL. Neither request requires a Data Package file.

Readers pin the commit as follows.

1. For a published version number or range, select a live entry in `datapackage.json` and use its `fdl:commit` for every table in the read. The entry's `fdl:catalog` points to the Iceberg metadata directory. The REST endpoint is `<host>/rest/<commit>`.
2. Use the schema and current snapshot in the table response. Follow the snapshot's manifest list and manifests to locate data and deletes. Match columns by Iceberg field ID and apply deletion vectors before returning rows.
3. Report missing or unsupported Iceberg metadata. Keep the selected commit fixed.

Fetch the commit manifest for package information such as licenses, sources and descriptions.

## Data files

Data files are immutable and shared across versions. Tables imported with `fdl table add` are stored under `tables/`. DuckLake datasets keep their data files under the relative prefix configured in `fdl:ducklake.path`.

## What the host must do

- **Reading**: Serve files under the reader URL over HTTP(S) with `GET` and byte-range (`Range`) requests. For browser-based readers (such as Icebird or DuckDB-Wasm), the host must also send CORS headers allowing `GET`, `HEAD`, `Range`, and exposing `Content-Length` / `Content-Range` / `Accept-Ranges`.
- **Authentication (optional)**: Private or enterprise hosts may place an authentication proxy or gateway in front of the same static file layout (see [Credentials](/spec/credentials)).
- **Writing**: Read, write and conditional PUT (`If-None-Match` / `If-Match`). `fdl push` and `fdl publish` do not list files, but Amazon S3 answers 403 instead of 404 for a missing file without list access. `fdl repair` and `fdl expire` need list access; delete access is required for `fdl expire`.

## Forward compatibility

Published descriptors (`datapackage.json`, `datapackage-<commit>.json`, `fdl-lock.json`) allow unknown properties (`additionalProperties: true`). Readers must ignore properties they do not recognize. This guarantees that future additions — such as Iceberg partition specs or archiving old version entries out of `datapackage.json` — remain non-breaking for FDL readers.

## Local commits before push

The CLI freezes each table in `.fdl/commits/<commit>/catalog/<schema>.<table>/metadata/v1.metadata.json` with its Iceberg v3 manifest list, manifests and any deletion vectors. Push generates Iceberg metadata and deletion vector references using the destination URL.

With two local commit IDs, `fdl diff <old> <new>` works without a host. It uses the frozen snapshots, including deletion positions, without reading Parquet or the working dataset. Missing or inconsistent metadata is an error. Explicit host selectors and published version numbers use the distribution path.

If a build restores only `.fdl/HEAD` and the exact published `.fdl/commits/<commit>/datapackage.json`, run `fdl commit --to <host>` to reconstruct a missing `catalog/` from that commit. Retrying `fdl push <commit>` or `fdl publish <commit>` on the same host also recovers it. The CLI checks the dataset ID, commit ID, active version, manifest hash and original bytes. It leaves existing directories in place and rejects incomplete metadata. Legacy manifests containing file lists can still be read offline.
