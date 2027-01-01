---
title: Layout
description: The files that FDL writes to a host, their Data Package 2.0 and Iceberg v3 formats, and host requirements.
---

A host is a prefix of an object-storage bucket or a directory served over HTTP. This page defines the files under a host root.

Publishers can use DuckLake tables or import CSV, JSON or Parquet directly with `fdl table add`. The FDL CLI packages tables and descriptions, freezes their contents with `fdl commit`, uploads them with `fdl push` and publishes a version with `fdl publish`. Readers cannot modify published versions.

| Path | Contents |
| --- | --- |
| `datapackage.json` | The version list (Data Package Catalog) |
| `datapackage-<commit>.json` | The immutable commit manifest (Data Package 2.0) |
| `releases/<version>.json` | Immutable publication record for one version |
| `releases/<version>.expired.json` | Record written when a version's data is expired |
| `commits/<commit>.db` | A copy of the DuckLake catalog, if the dataset has one |
| `commits/ID` | Package ID reserved at first push |
| `commits/HEAD` | The commit whose DuckLake catalog was pushed last |
| `catalog/<commit>/<schema>.<table>/metadata/` | Iceberg v3 metadata of one table |
| `catalog/shared/<origin>/<schema>.<table>/metadata/` | Experimental immutable Iceberg metadata shared across commits |
| `rest/v1/config` | Static Iceberg REST catalog entry pointing at the latest version |
| `rest/v1/<commit>/…` | Static REST responses for readers of the latest version |
| `rest/<commit>/v1/…` | Static REST responses for readers of one pinned commit |
| `tables/…` | Parquet data files |
| `assets/<SHA-256>` | Named files, documents, guides and files referenced by asset columns |
| `profiles/<SHA-256>.json` | Statistical summary and sample rows of one table |

`<commit>` is a UUIDv7. A version number such as `1.2.0` is a SemVer label that the version list assigns to a commit.

FDL core does not generate a human-facing HTML page (such as a root `index.html`) at the host root. Static catalog websites and human-readable renderings are built separately from the normalized Data Package 2.0 manifests.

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
- Readers must locate each commit manifest by following the entry's `path` rather than assuming a hard-coded directory. Earlier preview hosts may still list `commits/<commit>.json`; following `path` preserves compatibility without moving published files.
- Each entry includes `created`, `fdl:author` and `fdl:published`, plus `fdl:message` if provided and `fdl:restored` for a restore.
- `fdl:expired` marks a version retired by `fdl host expire`. Expiring a version deletes its private Iceberg/REST metadata, the commit manifest referenced by the entry's `path` (whether `datapackage-<commit>.json` or a legacy `commits/<commit>.json`), and any data files, profiles, assets, and DuckLake catalog that are referenced by neither any remaining version nor any unpublished pushed commit. It also removes `hash` and `fdl:catalog` from the entry. Only the entry in `datapackage.json` (version number, timestamps, author, message, and `fdl:expired`) remains so expired version numbers are never reused. Readers treat entries with `fdl:expired` as unreadable versions.
- `fdl:withdrawn` is a read-only marker for compatibility with existing published version lists that contain withdrawn entries. Readers treat entries with `fdl:withdrawn` as unreadable versions (skipping them during version resolution and refusing to read their data); withdrawn entries may omit `hash`, `created`, `fdl:published`, and `fdl:catalog`. FDL does not write new `fdl:withdrawn` entries.

## Caching and immutability

Only three paths are mutated in place:

- `datapackage.json` (`no-cache`)
- `commits/HEAD` (`no-cache`)
- `rest/v1/config` (`max-age=60`)

Every other published object — including `datapackage-<commit>.json`, `releases/<version>.json`, `profiles/<SHA-256>.json`, `assets/<SHA-256>`, `tables/…`, `catalog/<commit>/…` and `rest/…/<commit>/…` — is **immutable** once written and may be cached aggressively (for example `max-age=31536000, immutable`). `fdl host expire` deletes objects rather than overwriting them, removing the commit manifest at the entry's `path` last so an interrupted run can resume safely. To remove mistakenly published data from a host, publish a clean version without the data first and then run `fdl host expire` on every affected version — any shared file that is still referenced by another remaining version or an unpublished pushed commit is kept and is not deleted while another version or pushed commit references it (copies already fetched by readers or external caches cannot be retracted).

## Publication records

`releases/<version>.json` holds the version list entry as originally published (metadata entry only, without row data or column bounds). A record never changes. `fdl host expire` adds `releases/<version>.expired.json`. `fdl host repair` rebuilds `datapackage.json` from `releases/`. Readers do not need these files.

`fdl host expire` protects files referenced by retained releases and unpublished pushed commits. After shared-file cleanup and before catalog and descriptor removal, it records the commit ID, version and descriptor hash in `expiration/<commit>.json`. Resume checks this record. Without the record, missing required descriptors or Iceberg metadata stop deletion. Shared table metadata is removed after this checkpoint and before REST removal. The checkpoint includes per-table shared path hashes to verify against remaining REST responses on resume. Delete only the JSON and two Avro objects after the last reference is gone.

The first push reserves the package ID. Writers need read and conditional create access to `commits/ID`, which contains the UUID followed by a newline. Push and publish check the reservation, release list and latest active manifest for identity conflicts. Expiration leaves the reservation in place.

`fdl push`, `fdl publish`, `fdl host repair` and `fdl host expire --yes` use `.fdl-publish.lock` to serialize host writes. Local hosts use a temporary file. S3 hosts record a UUID (`owner`), acquisition time (`acquiredAt`) and origin (`source`) in JSON. Writers update `heartbeat` about every 10 seconds and set `owner` to `null` with a conditional PUT on release. See [Publishing](/guides/publishing) for crash recovery.

## Commit manifests

The commit manifest sits at the host root. Resolve relative paths for documents and assets from this root.

A commit manifest conforms to `https://fdl.queria.io/schemas/v2/manifest.json`. It uses Data Package properties. Table resources omit both `path` and `data`, so the manifest does not claim full Data Package 2.0 compliance. Standard properties (`id`, `name`, `title`, `description`, `keywords`, `languages`, `homepage`, `created`, `licenses`, `sources`, `contributors`, `resources`) carry the dataset's primary metadata; FDL-specific extensions use `fdl:` + lowerCamelCase (see [Metadata and export](/spec/metadata)).

### Table resources

- Every table resource has `type: "table"`, `format: "parquet"`, `mediatype: "application/vnd.apache.parquet"`, and `schema`. A resource without `type: "table"` is not a table.
- `name` is **always fully qualified** as `<schema>.<table>` (for example `main.sales`), including tables imported into `main` via `fdl table add`.
- New commits omit `path` and `fdl:files` on tables. Read files, columns, deleted rows and statistics from Iceberg. Version entries and documents keep their paths.
- Republishing preserves the exact bytes of an existing manifest. Legacy tables may include `path` and the following file records.
- Each entry in `fdl:files` has `path`, `bytes`, `rows` and, when available, `hash`, `lower`, `upper`, `nulls`, and `deletes`.
  - `lower` and `upper` record per-file column bounds as JSON strings keyed by `fdl:id` for both DuckLake tables and tables imported with `fdl table add`, normalized by column type:

    | Column type | String format | Example |
    | --- | --- | --- |
    | `boolean` | Lowercase `"false"` or `"true"` | `"true"` |
    | `int`, `long` | Base-10 signed integer without leading zeros or `+` | `"-42"`, `"1000"` |
    | `float`, `double` | Finite base-10 decimal string; files containing `NaN` or non-finite values omit `lower` and `upper` for that column | `"-1.5"`, `"0.0"`, `"1e-6"` |
    | `decimal(p,s)` | Base-10 number with exactly `s` fractional digits, and no `.` if `s` is 0. For DuckLake columns that are or were decimals of more than 18 digits, the values come from the Parquet file if it is in the dataset directory, or from an earlier commit with the same file, and are left out otherwise. DuckDB 1.5.0 to 1.5.4 recorded wrong ones in the catalog | `"-0.50"` |
    | `string` | Raw UTF-8 string value (ordered by UTF-8 bytes) | `"Tokyo"` |
    | `date` | ISO 8601 calendar date `YYYY-MM-DD` (4-digit zero-padded year `0000`–`9999`) | `"2026-12-25"` |
    | `time` | ISO 8601 local time without timezone, `HH:MM:SS.ffffff` (exactly 6 fractional digits, microsecond precision) | `"09:30:00.000000"` |
    | `timestamp` | ISO 8601 local date-time without timezone, `YYYY-MM-DDTHH:MM:SS.ffffff` (`T` separator, exactly 6 fractional digits, microsecond precision) | `"2026-12-25T09:30:00.000000"` |
    | `timestamptz` | ISO 8601 / RFC 3339 instant normalized to UTC with trailing `Z`, `YYYY-MM-DDTHH:MM:SS.ffffffZ` (`T` separator, exactly 6 fractional digits, microsecond precision; offsets such as `+09:00` or `+00:00` are converted to `Z`) | `"2026-12-25T01:20:00.123456Z"` |

    Coarser temporal precisions are zero-padded to 6 fractional digits; finer precisions (such as nanoseconds) are widened conservatively to microseconds (floor for `lower`, ceil for `upper`). When converting floating-point zero bounds (`0`, `0.0`, `-0.0`) to formats with signed-zero ordering such as Iceberg, readers widen `lower` to `-0.0` and `upper` to `+0.0`. If a value cannot be represented in these formats (for example, dates outside 4-digit years), that column's bound is omitted so readers scan the file.
  - `nulls` records top-level null counts keyed by `fdl:id`.
- When available, `fdl:profile` points to `profiles/<SHA-256>.json` with `path`, `bytes` and `hash`.

### Nested column types

A column with `fdl:type` set to `list`, `map` or `struct` carries its own positive 32-bit signed integer `fdl:id` and the following children. Each child is an object with a positive 32-bit signed integer `fdl:id` and a nonempty `fdl:type`. Apply the same rules recursively. Only the outer column needs the Data Package `type`.

- A list has one `fdl:element`.
- A map has both `fdl:key` and `fdl:value`.
- A struct has a nonempty `fdl:fields` array. Each member also has a nonempty `name`.

Use these child properties only for their corresponding type.

### Keys in the commit manifest

Table constraints follow Table Schema 2.0 under `schema`:

- `schema.primaryKey`: array of column names (rejects nulls and duplicates)
- `schema.uniqueKeys`: array of column-name arrays (rows with any null key component are skipped)
- `schema.foreignKeys`: array of `{ "fields": [...], "reference": { "resource"?: "<schema>.<table>", "fields": [...] } }` (omit `resource` for a self-reference; referenced columns must form a primary or unique key; non-null keys must match a target row)

`fdl:unchecked` lists any constraint kinds (`primary_key`, `unique_keys`, `foreign_keys`) that could not be verified at commit time. An empty array means all declared keys were checked and passed.

### Named file resources

A [file declared in the source `resources`](/guides/publishing#named-files) has no `type`. Readers find its `name` in the selected commit manifest and resolve `path` from the host root. Authors use `fdl:sourcePath` to restore the file. Files with identical bytes share one object. Each `<SHA-256>` below stands for the same 64 lowercase hexadecimal digits.

```json
{
  "name": "financials",
  "path": "assets/<SHA-256>",
  "fdl:sourcePath": "semantic/financials.ossie.yml",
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
| `fdl:parent` | Parent commit ID, if any |
| `created`, `fdl:author`, `fdl:message` | Timestamp, author and message of the commit |
| `fdl:gitHead` | Checked-out Git commit hash, if any |
| `fdl:restored` | Commit whose content was restored, if any |
| `fdl:base` | Commit from which the other part was taken for `--data-only` / `--meta-only` |
| `fdl:ducklakeCatalog` | Optional copy of the DuckLake catalog (`commits/<commit>.db`) |
| `dependencies` | Locked versions of upstream datasets used to build the data |

## Iceberg metadata and static REST catalog

The static Iceberg REST catalog is the one supported way to read tables. The commit manifest describes them and lists versions and dependencies.

FDL writes **Apache Iceberg Format Version 3** for every table:

- Resolve each table through pinned REST `metadata-location`. The default is `catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json`. Shared tables use `catalog/shared/<origin>/<schema>.<table>/metadata/v1.metadata.json` within the same package root for that exact table. The origin is its creating lowercase UUIDv7. Never derive a table URL from `fdl:catalog` or fetch the originating release.
- Data files are named by their full reader URL under the host's `url`.
- Deleted rows from DuckLake become Iceberg v3 deletion vectors in a Puffin file (`data/deletes.puffin`).
- Top-level geometry columns are published as Iceberg v3 `geometry` with CRS preserved from the Parquet footer.
- `fdl push` writes read-only static Iceberg REST catalog responses under both `rest/<commit>/v1/` (pinned commit) and `rest/v1/<commit>/` (latest alias). `fdl publish` updates `rest/v1/config` with `overrides.prefix = "<commit>"`.
- On local filesystems (including static folders deployed to GitHub Pages), directory listings cannot share a path with a subdirectory, so listings are written as `index.html` inside each directory (for example `namespaces/index.html`). The HTTP server must serve `index.html` for directory paths.

### Reading tables through the catalog

An Iceberg v3 client can read a published table given the catalog URL and the table name. For example, to read `main.sales` at a fixed commit, connect to `<host>/rest/<commit>`. The client reads `v1/config` and loads `v1/namespaces/main/tables/sales` under that URL. Neither request requires a Data Package file.

Readers pin the commit as follows.

1. For a published version number or range, select a live entry in `datapackage.json` and use its `fdl:commit` for every table in the read. The `fdl:catalog` field records only the default private directory. The REST endpoint is `<host>/rest/<commit>`.
2. Use the schema and current snapshot in the table response. Follow the snapshot's manifest list and manifests to locate data and deletes. Match columns by Iceberg field ID and apply deletion vectors before returning rows.
3. Report missing or unsupported Iceberg metadata. Never fall back to a resource's `path` or `fdl:files`, or switch to a different commit.

The commit manifest provides package information such as licenses, sources and descriptions. Fetch it when that information is needed. Its file list plays no part in the table read.

## Data files

Data files are immutable and shared across versions. Tables imported with `fdl table add` are stored under `tables/`. DuckLake datasets keep their data files under the relative prefix configured in `fdl config ducklake --path`.

## What the host must do

- **Reading**: Serve files under the reader URL over HTTP(S) with `GET` and byte-range (`Range`) requests. For browser-based readers (such as Icebird or DuckDB-Wasm), the host must also send CORS headers allowing `GET`, `HEAD`, `Range`, and exposing `Content-Length` / `Content-Range` / `Accept-Ranges`.
- **Authentication (optional)**: Private or enterprise hosts may place an authentication proxy or gateway in front of the same static file layout (see [Credentials](/spec/credentials)).
- **Writing**: Read, write and conditional PUT (`If-None-Match` / `If-Match`). By default, `fdl push` and `fdl publish` do not list files. With `FDL_LIST_RELEASES=1`, they may list `releases/` on S3 and fall back to individual checks if listing is denied. Independently, `FDL_LIST_CATALOG=1` allows `fdl publish` to list Iceberg and REST keys for the selected commit. Amazon S3 answers 403 instead of 404 for a missing file without list access. `fdl host repair` and `fdl host expire` need list access; delete access is required for `fdl host expire`.

## Forward compatibility

Published descriptors (`datapackage.json`, `datapackage-<commit>.json`, `fdl-lock.json`) allow unknown properties (`additionalProperties: true`). Readers must ignore properties they do not recognize. This guarantees that future additions — such as Iceberg partition specs or archiving old version entries out of `datapackage.json` — remain non-breaking for FDL readers.
