# FDL v2 design decisions

[日本語](decisions.ja.md)

This page records what has been decided for FDL v2. The specification and the implementation build only on the entries here. To change a decision, keep the original entry and add a new one that says "replaces #N".

## Decisions

### 1. Audience and hosting (2026-12-20)

The first audience is the existing FDL datasets. The goal is that anyone can distribute a dataset from any place that serves static files, such as GitHub Pages, Cloudflare Workers static assets, or self-hosted object storage. A distribution must be readable with HTTP GET and Range requests alone.

### 2. URLs in distribution metadata (2026-12-20)

Iceberg v3 metadata refers to data files by absolute URL. FDL writes that URL for each host: when publishing, and when rewriting a copied folder. A release that has just been created contains no URL. FDL does not wait for Iceberg v4 and its relative paths.

- Rejected: a custom format with relative paths, because standard Iceberg readers could not read it
- Evidence: manifests and Puffin files also contain absolute URLs. Rewriting only metadata.json does not move a distribution (verified)

### 3. No build step (2026-12-20)

FDL does not produce data: it does not run dbt, SQL models or scripts. It only imports a single file that DuckDB can read, such as CSV, JSON or Parquet, as one table.

### 4. No edit history (2026-12-20)

FDL has no commit, branch or merge. Its unit is the release, which refers to its parent releases. `fdl release` freezes the content and `fdl publish` makes it public. A release can stay unpublished. Source history belongs in git or a similar tool. Storing DuckLake's metadata.db and merging rows by primary key are removed from FDL.

### 5. Release manifest (2026-12-20)

A release is described by one Data Package 2.0 datapackage.json. Each table is one resource. `path` lists the relative paths of its Parquet files and `schema` describes its columns. Column IDs, delete files, views and parent releases go in extension properties prefixed with `fdl:`. The manifest contains no URL.

- Rejected: the custom version.json and tables.json

### 6. `_meta` schema (2026-12-20)

Metadata is exposed to SQL in the `_meta` schema. Its content is generated from the release's datapackage.json and written as Iceberg tables together with the data tables when publishing.

### 7. Where descriptions are written (2026-12-20)

Descriptions of tables and columns can be written in datapackage.json, or per table in `*.fdl.yml` or `*.fdl.md` (front matter and Markdown). They are merged into one datapackage.json when releasing.

### 8. Duplicates are errors (2026-12-20)

If the same property is written in more than one place, merging stops with an error that names every place. There is no precedence order.

### 9. When sources are merged (2026-12-20)

Sources are merged into one datapackage.json by `fdl release`. `fdl check` runs the same merge without creating a release, and `fdl preview` shows the tables before a release.

### 10. Layout (2026-12-20)

```text
versions/<V>/datapackage.json   release manifest (no URL, immutable)
versions/<V>/catalog/…          Iceberg metadata and _meta written with this host's URL
tables/…                        data files and delete files shared across releases
assets/…                        shared attachments
```

- The directory is named `catalog/`, not after a technology such as `iceberg/`
- There is no `index.json`. datapackage.json lists the tables
- datapackage.json is the last file written to a host, and readers enter through it. The order is data files, then `catalog/`, then datapackage.json. How names and versions point to a release is an open question
- When an existing DuckLake dataset is migrated, its delete files are converted to Puffin deletion vectors. The original Parquet files are not rewritten
- FDL uses DuckDB 2.x where it reads data, such as importing files and verifying output. Readers of a distribution only need a standard Iceberg reader. With DuckDB 1.5.3, row counts after applying deletes varied between parallel runs

### 11. Commands (2026-12-20)

An author runs `init`, `add`, `docs init`, `check` and `preview`, `release`, then `publish`. The names are provisional and will be settled together with the commands for dataset users.

| Command | Role |
| --- | --- |
| `fdl init` | Create datapackage.json, README.md and .gitignore |
| `fdl add` | Import a single file as a table |
| `fdl docs init` / `fdl docs validate` | Generate and check per-table description files |
| `fdl check` | Merge and check the sources |
| `fdl preview` | Show tables and descriptions before a release |
| `fdl release VERSION` | Freeze an immutable release |
| `fdl publish URL` | Upload to a host and write `catalog/` with its URL |

### 12. Profiles and search indexes (2026-12-20)

FDL computes profiles (column statistics and sample rows) when releasing and writes them to `_meta`. Search indexes are not part of the first implementation and will be considered later.

## Open questions

- How versions are named
- Name resolution and the commands for dataset users (install, update, lock file, registry)
- GC and retention. The file lists in datapackage.json do not cover attachments; the columns that refer to them must be read
- How views are read: whether to also write Iceberg view metadata, and which readers can run them. Their definitions are stored in `fdl:` properties (#5)
- Where the migration from existing DuckLake datasets lives: in FDL or in a separate tool
- Whether `fdl export --site` is needed
- The name of the command that rewrites URLs in a copied folder
- Separating file import and its DuckDB dependency
- Encoding deletion bitmaps when using iceberg-rust
