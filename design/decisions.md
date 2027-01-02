# FDL v2 design decisions

[日本語](decisions.ja.md)

This page records what has been decided for FDL v2. The specification and the implementation build only on the entries here. To change a decision, keep the original entry and add a new one that says "replaces #N".

## CLI versioning (2026-12-31)

Release the Rust CLI as 0.51.0 after the Python CLI 0.50.2. Pin 0.50.2 for workflows that depend on the Python commands or modules. Keep the existing 2.0.0 previews and the `schemas/v2/` URLs. Dataset versions are independent of CLI releases.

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

### 5. Release manifest (2026-12-20, views replaced by #37)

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

### 13. Commits without branches (2026-12-20, replaces part of #4)

FDL has commits. History is a single line that follows parent references, and a commit may take an older commit as its parent to fix an earlier version. FDL has no named branches, merge, clone or pull.

### 14. Lifecycle (2026-12-20, replaces the flow in #9 and #11)

1. Update: data is produced with `fdl add` or an external tool and placed in storage
2. `fdl commit`: reads the per-table file lists (from a DuckLake catalog, see #18), merges the description sources, computes profiles and writes datapackage.json with a parent reference
3. `fdl push`: uploads the commit to a host and generates `catalog/` with that host's URL. A pushed commit can be read only by its ID
4. `fdl publish <commit>`: gives a pushed commit a version number, lists it and makes it the latest. Data is not uploaded again

Publishing a commit publishes its whole content, so an older commit can be published while newer ones stay unpublished. `fdl check` and `fdl preview` run the merge without committing.

### 15. Version numbers (2026-12-20)

Versions follow semver. `fdl publish` chooses the number from the difference to the previously published version following decision 54. An author can only raise the level. Users choose an exact version (`@1.4.27`), a compatible range (`@^1`) or the latest (`@latest`).

### 16. Files already on the host (2026-12-20)

Data files that already exist on the host are referenced, not uploaded. `path` stays relative to the host root. `fdl commit` reads only their size, the Parquet footer (by Range) and the ETag. A file on a different host cannot be referenced.

### 17. Host configuration (2026-12-20)

Hosts are named in the source datapackage.json under `fdl:publish`. `fdl commit` removes this property, so the committed manifest has no URL. Credentials come from environment variables.

### 18. DuckLake input and approval (2026-12-20)

FDL reads a DuckLake catalog as an input to `fdl commit`. It reads only the current state, not the history. Requests for approval before publishing belong to the host, not to FDL. FDL provides `fdl publish` and `fdl diff`.

### 19. Layout by commit (2026-12-20, replaces the layout in #10)

```text
datapackage.json                 version list (Data Package data catalog)
commits/<ID>/datapackage.json    commit manifest (no URL, immutable)
commits/<ID>/catalog/…           Iceberg metadata and _meta written with this host's URL
tables/…                         data files and delete files shared across commits
assets/…                         shared attachments
```

A pushed commit has no version number yet, so directories are named by commit ID. The version list at the root uses `profile: data-package-catalog`. Each resource is one published version with `path` to the commit manifest, `hash` (SHA-256 of its bytes), `fdl:version`, and the optional flags `fdl:default` (latest) and `fdl:withdrawn`. `fdl publish` rewrites only this file. The write order and the other rules in #10 stay.

### 20. Federation (updated 2027-01-01)

Each host maintains the authoritative version list. Registries may offer their own discovery and notification services.

Use `fdl install`, `fdl uninstall` and `fdl list` for dependencies. Use `fdl add` and `fdl remove` for local tables (#98). Adding a dependency without a version records ^V and locks the resolved version V.

Use Queria by default. An explicit registry or FDL_REGISTRY replaces it completely. Resolve names under the selected base at `owner/dataset/`. Use `owner/dataset@range` for the default registry and an explicit URL and range for other hosts. Lock format 2 stores the declaration, URL, dataset ID, version, commit and manifest hash for each dependency. Publication sends no ping. See the [dependency specification](../docs/spec/dependencies.md).

### 21. Manifests at the host root (2026-12-20, replaces the layout in #19; manifest location replaced by #42)

```text
datapackage.json               version list
<ID>.datapackage.json          commit manifest (no URL, the same bytes on every host)
tables/…  assets/…             shared data files and attachments
catalog/<ID>/<table>/metadata/…   Iceberg metadata with this host's URL
```

Data Package resolves relative paths from the directory of the descriptor and forbids `../`. A manifest at the root keeps `tables/…` valid for standard Data Package tools, so there is one manifest and its `hash` is the same on every host. Each entry in the version list also has `fdl:catalog`, the directory of that version's Iceberg metadata. Readers follow it instead of a fixed path, so a host can move to a new URL by writing Iceberg metadata to a new directory and then rewriting the version list, without overwriting files that readers may be reading. Attachments are listed as one resource per file, so references can be collected from the manifests alone.

Accepted limitations: the version list is the only file that changes, so a host without conditional writes needs a single writer; CDN caching can delay a new version; Iceberg files are not covered by `hash`; a copied folder needs FDL to rewrite URLs; one manifest is added to the root for every pushed commit.

- Rejected: an FDL-specific original plus a standard manifest with absolute URLs generated for each host, because the manifest `hash` would differ between hosts

### 22. Implementation language (2026-12-20, decided 2026-12-17)

FDL v2 is written in Rust. Iceberg metadata, manifests and Puffin files are written with the iceberg crate without a REST catalog, and file import uses DuckDB through the duckdb crate. The Python CLI stays the current FDL until v2 replaces it, and v2 is developed on the `v2` branch.

### 23. Manifest properties and naming (2026-12-20)

- Commit IDs are UUIDv7
- The first published version is 1.0.0
- A host in `fdl:publish` has `url` (where it is served) and `dir` (where FDL writes). Settings for object storage are not decided yet
- Iceberg metadata is named `v1.metadata.json` under `catalog/<ID>/<table>/metadata/`
- FDL properties in a commit manifest:

| Property | Where | Content |
| --- | --- | --- |
| `fdl:commit` | package | Commit ID |
| `fdl:parent` | package | Parent commit ID |
| `fdl:lastColumnId` | resource | Highest column ID issued, so IDs are never reused |
| `fdl:id` | field | Iceberg field ID |
| `fdl:type` | field | Iceberg type |

### 24. Deleted rows (2026-12-20)

Rows deleted in a DuckLake table stay in its data files and become Iceberg deletion vectors, written by `fdl push` in one Puffin file per table. The table's content is what Iceberg readers return. A tool that reads the files listed in a resource's `path` directly also sees deleted rows. Authors who want files without deleted rows rewrite them in DuckLake before committing.

Reference DuckLake files in place. Write a partitioned DuckLake table as an unpartitioned Iceberg table.

### 25. Avoid duplicate table paths (2026-12-20, updated by #74)

Tables can have hundreds of files. Duplicate paths made descriptors large, and opening Parquet files directly exposed deleted rows (#24). Names, descriptions and `schema.fields` use the Data Package conventions.

- Rejected: a placeholder string in `path`. Standard tools would try to fetch it as a file

### 26. Column types without an Iceberg counterpart (2026-12-20)

JSON columns are distributed as Iceberg strings with the Data Package type `any`. Geometry columns are distributed as Iceberg binary holding WKB, because the Iceberg library FDL uses has no geometry type yet. FDL switches them to the Iceberg v3 geometry type once the library supports it, as a major version of each affected dataset.

### 27. Descriptions come in as tabledoc JSON (2026-12-21, replaces #7, #8 and #9; replaced by #29)

Tables and columns are described with [tabledoc](https://tabledoc.queria.io/). FDL does not read the description files. It takes one JSON file written by `tabledoc export --json`, which follows `https://tabledoc.queria.io/schemas/description/v1.json`. tabledoc collects the files, checks for duplicates, handles languages and reads from dbt. FDL therefore has no `*.fdl.yml` or `*.fdl.md`, no merging of descriptions, and no `fdl docs`, `fdl check` or `fdl preview`.

- Rejected: writing descriptions with Data Package properties. Values in several languages, column semantics (`entity`, `dimension`, `granularity`), metric definitions (`metrics`), synonyms and coverage cannot be written, so most of it would become `fdl:` extensions
- Rejected: FDL reading tabledoc's YAML and converting it. That would keep a second implementation of tabledoc's work in Rust
- Open: how the description JSON is carried in the commit manifest

### 28. FDL builds `_meta` from the descriptions (2026-12-21)

`fdl commit` builds the `_meta` tables from the descriptions and they are distributed with the data tables. The tables have the same shape as the `_tabledoc` tables tabledoc wrote into DuckLake. Datasets stop writing `_tabledoc` tables into DuckLake, and FDL skips the `_tabledoc` schema when it reads a DuckLake catalog.

- Reason: descriptions have one source, and datasets that do not use DuckLake get the same tables. The shape does not change, so current readers keep working
- Rejected: FDL distributing the tables tabledoc wrote into DuckLake like any other table. The descriptions would exist only inside DuckLake, out of sight of the manifest and checks

### 29. tabledoc becomes part of FDL (2026-12-21, replaces #27)

The description format for tables and columns (the tabledoc v1 vocabulary) becomes part of the FDL specification, and FDL reads the description files itself. tabledoc is archived after v2 is released.

- File names: one of `<table>.fdl.yml` or `<table>.fdl.md` per table; both is an error. A `.fdl.md` has the keys of a `.fdl.yml` in its front matter, and its body is the table's guide. Existing `*.tabledoc.yml` and `<table>.md` files are converted and rewritten
- `$schema` moves to an FDL URL
- Moved into FDL: collecting description files, checking them with the JSON Schemas and the error rules, languages, the license and identifier lists, matching dbt models, and placing documents
- Not moved: writing into DuckLake (not needed after #28), and Markdown and static site output (left in the open question about `fdl export --site`)
- Checks include what tabledoc could not do: matching against the table's actual columns (that the columns in `columns` and `primary_key` exist)
- `fdl check` and `fdl preview` stay, as commands that read and check without committing
- Rejected: taking only tabledoc's JSON (#27). Descriptions would need a second tool, and could not be matched against the table's columns

### 30. Dataset descriptions in datapackage.json, schemas and tables in `*.fdl.yml` (2026-12-21)

The description of the whole dataset (title, description, licenses, sources, contributors, coverage and so on: what `tabledoc.yml` holds today) is written in the source datapackage.json, next to FDL's settings (`fdl:publish`, `fdl:ducklake`). Schemas and tables are described in `*.fdl.yml` or `*.fdl.md`.

- Reason: what an author writes about the dataset and what they write per table are told apart by the kind of file

### 31. Values in several languages in datapackage.json (2026-12-21)

Human-readable strings in the source datapackage.json, such as `title` and `description`, are written as in `*.fdl.yml`: a string, or a map from BCP 47 tags to strings (`{"ja": "…", "en": "…"}`). A plain string is read in the dataset's `language`.

- Reason: the same form as table descriptions, read by one piece of code. The manifest is validated against the FDL profile (#25)
- Rejected: a primary-language string plus an `fdl:` extension for other languages. The same values would be handled in two forms

### 32. A description file names what it describes (2026-12-21)

`*.fdl.yml` and `*.fdl.md` name their subject inside the file: `table: <schema>.<table>` for a table, `schema: <schema>` for a schema. File names and locations are free and are not used to find the subject.

- `fdl commit` matches them against the actual tables and fails on a description of a table or schema that does not exist
- The same property of the same subject in two files is an error
- Reason: in dbt projects model folders do not match schemas, so finding the subject by location would mean parsing dbt's configuration. Moving a file does not change its subject
- Rejected: finding the subject from directory names and names such as `index.fdl.yml`, for the dbt problem above

### 33. Importing descriptions from dbt (2026-12-22)

With `fdl:dbt: {"manifest": "target/manifest.json"}` in the source datapackage.json, `fdl commit` reads model and column `description`, primary key constraints, and semantic layer entities, dimensions and metrics from dbt's manifest.json. Tables are matched by the model's schema and alias. The same property in both the manifest and a `*.fdl.yml` is an error, and so is a configured manifest that is missing.

- Rejected: reading the manifest without configuration when `dbt_project.yml` exists. A missing manifest would then be skipped silently
- Other tools are added when needed. The next candidate is DuckLake comments set with `COMMENT ON`

### 34. Writing the version list (2026-12-22; history reads replaced by #42, and `history/` by #62)

`fdl publish` remembers the ETag of the version list it read and writes it conditionally (`If-Match` on object storage, `If-None-Match: *` when there is no list yet, a lock file in a local folder). On a mismatch it reads the list again, adds its version again and retries. Before writing, it copies the old list to `history/<time>.datapackage.json`.

- Reason: versions from concurrent publishes are all kept, and a mistaken publish can be undone from the copy
- Rejected: failing on a mismatch. One of two queued CI publishes would always fail

### 35. Descriptions in the manifest and how `_meta` is built (2026-12-22)

- Manifest: dataset descriptions at the top level, table descriptions on each resource, column descriptions in `schema.fields`, normalized to language maps. The manifest is validated against the FDL profile (#25)
- `_meta`: `fdl commit` writes Parquet with DuckDB and lists each table as an ordinary resource named `_meta.<table>`. Push and Iceberg generation treat them like any other table
- Vocabulary: tabledoc v1 minus `title_reading`, `issued`, `distributions`, `sql` and `depends_on`, which no dataset uses (0 of 1,283 files)
- Documents (guides and `documents`) are read and checked; they are distributed as decided in #59

### 36. Details of reading descriptions (2026-12-22)

- Plain strings without a dataset language are read as `und`. Table names without a schema are read in the `main` schema
- `title`, `description` and other description keys on resources and fields of the source datapackage.json are read as descriptions. The same property in a `*.fdl.yml` is an error
- `repository` is written in datapackage.json and is not filled in from Git
- Tables without a description are listed by default. With `"fdl:undescribed": "hidden"` in datapackage.json they get `hidden: true`. `hidden` on a table or schema takes precedence, and `hidden: true` on a schema applies to all its tables

### 37. Views are not distributed (2026-12-22)

FDL distributes tables only. DuckLake views are left out of commits, and a description whose subject is a view is an error. A dataset that wants to distribute a view builds it as a table.

- Reason: a view definition is SQL text that only tools able to run it can open. Iceberg views are managed by a catalog, and no tool was found that opens one from files
- Rejected: running views at commit and distributing the results as tables. A view over a stored intermediate table would keep the same rows twice
- Rejected: carrying definitions in an `fdl:` extension for readers to create. Only DuckDB could open them

### 38. Writing to object storage (2026-12-22)

A host in `fdl:publish` has `url`, used by readers, and `store`, where FDL writes. `store` is a local folder or `s3://<bucket>/<prefix>/`. FDL writes directly to any store with the S3 API (S3, R2, GCS, MinIO and others). Credentials and the endpoint are not written in datapackage.json; they come from the standard AWS environment variables (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL` and others). Writes go through OpenDAL.

- Reason: FDL performs the conditional writes of #34, and credentials are passed the same way as in v1
- Rejected: writing only to a local folder and syncing with rclone or similar. Conditional writes would not be available

### 39. Publish checks the manifest on the host (2026-12-22)

`fdl publish` compares the hash of the commit manifest on the host with the local commit and stops if they differ.

- Reason: a commit pushed with different content is never published as if it were the local one

### 40. Datasets moved from v1 stay at the same prefix (2026-12-22)

A dataset distributed with v1 is moved to v2 by adding the v2 files under the same prefix. The file names do not overlap (v1 uses `fdl.json`, `HEAD`, `refs/` and `versions/`; v2 uses `datapackage.json`, `commits/`, `catalog/`, `rest/` and `history/`). Tables from DuckLake point at the Parquet files v1 already placed under `tables/`.

- v1 cleanup, which deletes data files no v1 version reaches, does not know v2 manifests. It is stopped for datasets with a v2 manifest until v1 is retired
- Reason: no data is copied, and v1 readers keep working during the move
- Rejected: a separate prefix for v2. All data would be copied, doubling storage and transfer

### 41. Readers use a dataset name and version, and Iceberg tables keep their identity (2026-12-22; the second REST tree and the table UUID source replaced by #42)

Readers name a dataset and a version. They never build paths such as `catalog/<ID>/<table>/metadata/v1.metadata.json` or `tables/`.

- A lock file fixes the dataset, the resolved version, the commit ID and the manifest hash. Derive catalog URLs from the dataset root and commit. If the commit is gone, it is an error; FDL never switches to another version
- On hosts that can serve it (object storage such as R2 and S3), push writes a static Iceberg REST catalog per commit at `rest/<ID>/v1/…`: `config`, `namespaces`, `namespaces/<schema>`, `namespaces/<schema>/tables` and `namespaces/<schema>/tables/<table>`. `config` lists only these read endpoints. Namespaces have one level, the schema. Folders and GitHub Pages cannot hold a file and a folder with the same name (`namespaces` and `namespaces/…`), so there FDL readers resolve tables instead. Readers who pin a version connect to `<url>/rest/<ID>`
- Readers who follow the latest version connect to `<url>/rest`. Push also writes the same responses under `rest/v1/<ID>/…`, and publish rewrites `rest/v1/config`, whose `overrides.prefix` is the default version's commit, with a conditional write after the version list. It is the only catalog file that changes, so a reader never sees tables from two versions. The REST specification places `prefix` after `<endpoint>/v1/`, so the two entry points cannot share files
- Each table keeps one Iceberg table UUID across commits, derived from the dataset and the table name. Each commit adds a snapshot whose ID and sequence number increase with commits. Metadata holds only the current snapshot; choosing an earlier version stays with FDL
- Schema and table names match `[a-z_][a-z0-9_]*`, so they can be used unquoted in common engines. `fdl check` reports other names as errors. Column names are not restricted: many datasets keep the names of their source or of a standard, and engines accept them quoted
- Data stays at `https://` URLs. Readers that can read them (DuckDB, including DuckDB-Wasm with `ACCESS_DELEGATION_MODE 'none'`) are the supported readers. Engines that read only cloud storage are reached by adding a host on that storage
- Reason: v1 readers broke when a dataset moved its files, because they knew the layout. A table UUID that changes per commit makes engines treat each version as a new table, so they cannot follow updates, and changing it after readers connect breaks them
- Verified: DuckDB 2.0.1 and PyIceberg followed `overrides.prefix` from `config`; DuckDB 2.0.1 read all 423 tables of e_stat through a static catalog with row counts matching v1; on R2, catalogs of two versions returned each version's rows; DuckDB-Wasm 2.0.1 read through the catalog on R2 without changing its CORS rules
- Rejected: a vendor-specific DuckDB file of views as the output of `fdl install`. It serves only DuckDB

### 42. Layout revisions before release (2026-12-23, replaces the manifest location in #21, the history reads in #34 and the second REST tree and table UUID source in #41)

```text
datapackage.json                 version list, the only manifest at the root
commits/<ID>.json                commit manifest (no URL, the same bytes on every host)
history/<time>.json              copy of the version list before each rewrite
catalog/<ID>/<schema.table>/…    Iceberg metadata with this host's URL
rest/v1/config                   latest entry point
rest/<ID>/v1/…                   static REST catalog of one commit
tables/…  assets/…               shared data files and attachments
```

- Commit manifests move to `commits/<ID>.json`. #21 put them at the root so that `tables/…` resolved as Data Package relative paths, but since #25 a manifest has no resource `path` and does not validate as a standard Data Package. The root then holds one `datapackage.json`, the version list
- Publish does not read `history/`. A published version stays in the list for good; a withdrawn one gets `fdl:withdrawn`, and the default moves with `fdl:default`. The next number is chosen from the live list alone. `history/` is a backup for repairs by hand, and a list is never restored by copying an old one over it
- The latest entry point `rest/v1/config` has `overrides.uri` set to `<url>/rest/<default ID>` and no `prefix`. Clients then read the pinned catalog of the default commit, so each commit has one REST tree. Publish rewrites this file with a conditional write after the version list, as before
- `fdl init` writes a dataset ID (`fdl:id`, UUIDv7) to the source datapackage.json. Each table UUID is UUIDv5(dataset ID, `<schema>.<table>`). Two datasets with the same name get different UUIDs, and renaming a dataset keeps them
- The snapshot ID comes from the commit time and only increases along one line of commits. A dataset's commits are made in one line; two commits from the same parent in the same millisecond may share a snapshot ID
- Reason: the root no longer gains a file per commit; publish no longer reads every earlier list, which grew with the square of the number of versions; the REST files per commit are halved (1,045 to 523 for e_stat's 423 tables)
- Verified: DuckDB 2.0.1 and PyIceberg 0.12.0 followed `overrides.uri` from both entry points on a local HTTP server
- Rejected: `releases/<version>.json` created once per number. Numbers are kept by the list already, and a release written before a failed list update could not be told apart from a withdrawn one
- Rejected: a `prefix` containing `/` to share one tree. DuckDB and PyIceberg accepted it, but OpenAPI forbids unescaped `/` in a path parameter, so later clients may encode it

### 43. Commit and publish records (2026-12-24, adds to #13)

Commits are recorded the way Git does it, and publishing the way npm does it.

| Where | Property | Content | Modeled on |
| --- | --- | --- | --- |
| Commit manifest | `created` | When the commit was made (UTC, ISO 8601); a standard Data Package property | Git's date |
| Commit manifest | `fdl:author` | `name`, and optionally `email` | Git's author |
| Commit manifest | `fdl:message` | What changed. It may end with trailers in Git's form, such as `Built-From: …` | Git's message |
| Commit manifest | `fdl:gitHead` | HEAD of the source repository; left out outside Git | npm's `gitHead` |
| Version list | `fdl:published` | When the version was published | npm's `time` |

- The message is given with `fdl commit -m <message>`. Without `-m`, FDL opens an editor in a terminal and fails where there is none, such as in CI. An empty message is refused
- The author's name comes from an environment variable, then from Git's `user.name`; without either, the commit fails. Manifests are public, so Git's `user.email` is not copied automatically: an email is written only when it is given in an environment variable
- Nothing is committed when the tables and descriptions equal the parent's. A difference in only these properties is not a change
- `fdl publish` copies `created`, `fdl:author` and `fdl:message` to the version list, so a reader can show the history from the list alone
- A commit without these properties stays valid, and readers treat them as absent
- Reason: a commit ID gives only the time, not who changed what, and a manifest did not lead back to the code that made the data
- Rejected: relying on the source's Git history alone. An update that changes only data leaves nothing there

### 44. Profiles are JSON files (2026-12-24, replaces "writes them to `_meta`" in #12)

A profile is one JSON file per table. `fdl commit` makes it, stores it at `profiles/<SHA-256 of the JSON>.json`, and the table's resource in the commit manifest refers to it with `fdl:profile` (`path`, `bytes` and `hash`).

- The content is that of v1: the row count, statistics, common values and histogram of each column, the first rows, and the extent and a sample of shapes
- The name is the hash of the content, so commits share the files of tables that did not change. A table whose data files and columns equal the parent's is not profiled again
- The `type` of a column is the `fdl:type` of the commit manifest. Hidden tables get no profile
- A table whose data cannot be read is committed with a warning and without a profile
- Profiles are optional, and a reader must work without them
- Reason: a page or a search index needs only one small file, without starting a query engine
- Rejected: tables in `_meta`. Showing a preview would need a query engine
- Rejected: Iceberg statistics files (Puffin). No standard blob type holds first rows or common values
- Rejected: embedding in the commit manifest. Every commit would repeat the profiles of unchanged tables

### 45. What is accepted from DuckLake tables (2026-12-24, adds to #18)

- A table with rows inlined in the catalog, or with deletions recorded only there, is not committed. A registration without rows is accepted. Datasets write with `DATA_INLINING_ROW_LIMIT 0`
- `struct`, `map` and nested `list` are distributed as Iceberg `struct`, `map` and `list`. The manifest records the IDs, names and types of child columns recursively
- Integers without an Iceberg type, such as `int128` and `uint64`, are refused. The error names the table and column, and the dataset casts it to `BIGINT` or `DECIMAL`
- Reason: inlined rows are not in Parquet, so Iceberg cannot read them, and writing them out would make FDL produce data (#3). DuckDB writes `HUGEINT` to Parquet as double-precision floating point, so it cannot be distributed as an integer
- Rejected: FDL writing inlined rows to Parquet
- Rejected: distributing `int128` as `double`, which silently rounds large values

### 46. Every published version is kept (2026-12-24)

FDL never deletes a published version by itself. As with npm, a published number can be read at any time by default.

- Old versions are deleted only when the dataset's owner explicitly asks. A deleted number stays in the list and is not given to other content
- Commits that were never published, and files no commit refers to, may be deleted after a grace period. The check covers data files, delete files, attachments, profiles and Iceberg metadata
- Reason: a reader pinned to a number must not stop working one day. Commits share unchanged files, so keeping a version costs only what changed
- Rejected: keeping only the newest N versions by default. Pinned readers would break without having done anything

### 47. Going back to a version, and deprecation (2026-12-24, narrows `fdl:withdrawn`)

Both change only marks in the version list. No file is deleted, and a reader pinned to a number can still read it.

- `fdl default <version>` moves `fdl:default`, like npm's `dist-tag`. It sends readers back to an earlier version
- `fdl deprecate <version> -m <reason>` writes the reason to `fdl:deprecated`, like npm's `deprecate`. `--undo` removes it. Pages and tools show the reason
- The default version cannot be deprecated, and a deprecated version cannot be made the default. The other command has to run first
- After going back, `fdl publish` still numbers from the highest version and makes the published version the default
- `fdl:withdrawn` and `fdl withdraw` are kept for deleting the files of versions that hold data that must not be published (#46), as in v1
- Reason: when wrong data was published, readers can return to the previous version without waiting for a rebuild
- Rejected: publishing the earlier content again under a new number. Two numbers would hold the same content, and it would be unclear which to use

### 48. Deleting data that must not be published (2026-12-24, carries out #46)

- `fdl withdraw <version>... -m <reason> --yes` deletes it. Without `--yes`, it only prints what would be deleted and what would be kept
- It deletes the files that the named versions read and no remaining version reads: data, delete files and profiles, and the `catalog/<ID>/` and `rest/<ID>/` of the versions. A file that a remaining version also reads is listed with that version
- A commit without a version goes too when it reads a deleted file, with the files that only it reads
- The versions stay in the list with the reason (`fdl:withdrawn`), and their numbers are not used again
- `commits/<ID>.json` is replaced by a record of only the reason and the paths of the deleted files (`fdl:deleted`). The manifest cannot stay, because it holds the minimum and maximum of columns. Push reads the record and refuses commits that read a deleted file, except the files of `_meta`, which hold only descriptions. A mirror can delete its copies by the same record
- The list is written first, then the data goes, then the manifests. The manifests name the files to delete, so an interrupted run can be repeated
- The latest version cannot be withdrawn. Publish a version without the data first
- Rejected: deleting the files of the named versions even when a remaining version reads them. The remaining version would become unreadable

### 49. FDL alone completes a publication (2026-12-24)

- Publishing, going back, marking a version and deleting are done once FDL has changed the files on the host. The version list alone determines the default version
- A service that lists datasets reads the published files. It checks conditions such as approval and storage limits when it serves them
- For edits on a page, the service runs FDL on behalf of the user
- Reason: the default is the same wherever the dataset is read, and services do not each need their own way to publish

### 50. Data updates and description edits are separate (2026-12-24)

- A data update carries over the descriptions of the latest version and replaces only the data, statistics and profiles. A description edit reuses the data files and replaces only the descriptions
- Both make a new version. One version holds the data and the descriptions of that moment
- Each dataset has one source for its descriptions: either YAML in a repository or the latest version on the host
- Reason: a scheduled update does not overwrite descriptions edited by hand
- Rejected: keeping descriptions outside versions. They would not match the columns of older versions
- Rejected: layering edits over the YAML. It would be unclear which one applies

### 51. No `_meta` tables (2026-12-24, replaces `_meta` in #6, #28 and #35)

- Descriptions are only in `commits/<ID>.json`. SQL reads them with `read_json`
- Schema descriptions and the mark of tables left out of listings are also written to the manifest. Both were only in `_meta`
- Table and column descriptions are also written to the standard fields of the Iceberg metadata
- Reason: `_meta` is a copy of the manifest that must be rewritten whenever a description changes, and it adds 16 tables to every dataset

### 52. Going back also publishes a new version (2026-12-24, replaces #47)

- The latest version is always the highest number. The list has no mark for it
- After a bad version, the content of an earlier version is published under a new number. If 1.0.1 is bad, the content of 1.0.0 is published as 1.0.2
- `fdl restore <version> -m <reason>` makes a commit with the content of that version. It reuses the data files. It can also restore only the data and keep the latest descriptions
- The manifest records which version was restored (`fdl:restored`, its commit ID) and the reason, which is required. Pages and tools can show on the versions in between that a later version went back
- There is no `fdl default` or `fdl deprecate`
- `fdl withdraw` (#48) stays, only for deleting data that must not be published. The latest version cannot be deleted, so a version without that data is published first
- Reason: versions are only added and the latest never goes back. No rule is needed to find the latest from marks
- Rejected: marking the bad version and moving the latest one back, like cargo's `yank`. It could warn readers pinned to that number, but every reader would have to check the marks to find the latest

### 53. Differences are computed, and messages are optional (2026-12-24, replaces the message rules in #43)

- Added tables, removed columns, changed types, row counts and description changes come from comparing the manifests of two versions. `fdl diff <version> <version>` shows them. They are not stored in a file
- `-m` of `fdl commit` is optional. The reason of `fdl restore` is required (#52)
- The author stays as in #43: `name`, and optionally `email`. It is what the author states, not proof of who published
- Reason: messages of scheduled updates repeat the same sentence and do not say what changed. People are not asked to write what the manifests already show
- Limit: when values change but row counts do not, only the fact that the data changed is known

### 54. Choosing the version increment (updated 2027-01-01)

| Level | Example changes |
| --- | --- |
| major | Remove or rename a table or column, change a column type, change or remove a primary key, or remove a unique or foreign key |
| minor | Add a table, column or key, add or remove a document, or replace an upstream dataset |
| patch | Update rows, edit a title or description, revise an existing document, or update the version of the same upstream dataset |

- `fdl publish` decides by comparing with the manifest of the previous version. `--minor` and `--major` can only raise it
- FDL cannot tell when the meaning of values changes while the columns stay the same, such as a new definition of a total. The author raises it with `--major`
- Restoring an earlier version also makes a major version when tables or columns go away
- Removing a key can make an existing join duplicate or lose rows, so removing a key requires a major version
- Rejected: serial numbers 1, 2, 3. They do not tell whether a change breaks readers

### 55. Names for versions (2026-12-24)

- The commit ID (UUIDv7) identifies the content. The semver number and names are both labels that point to a commit, like Git's commits and tags
- `fdl tag <name> <version>` names a published version. The name goes to `fdl:tags` in the version list. Names are optional, and a version can have several
- A name cannot move to another version. The same name always means the same data
- Every published version gets a semver number. The latest version, and whether a change breaks readers, follow from the number
- Rejected: publishing under a name without a number. Readers could not tell which one is newer or whether it still works for them
- Rejected: names that can move, like npm's `dist-tag`. The data read under one name would change without notice

### 56. File hashes, and publishing only complete versions (2026-12-24)

- `fdl commit` writes the SHA-256 of each data file to the manifest. The version list holds the hash of the manifest, so anyone can check that a file is what the author published
- DuckLake does not record hashes. A file of the previous commit keeps its hash, and a new one is read from the dataset directory. A new file that is only on the host has no hash, and `fdl commit` warns about it
- `fdl push` compares only the sizes of files that the latest version already lists. Reading the whole dataset on every push would take too long
- `fdl publish` checks that the host has every data file, profile and table metadata of the commit before it changes the version list. Pushing again brings back what is missing

### 57. Each commit keeps the DuckLake catalog (2026-12-24, replaces "FDL does not keep DuckLake's metadata.db" in #4)

- A build that writes only the rows that changed needs the DuckLake catalog that the last build left. `fdl commit` copies the catalog and `fdl push` puts the copy at `commits/<ID>.db`. The manifest records its path, size and hash as `fdl:ducklakeCatalog`
- `fdl fetch [version]` gets the copy and puts it where `fdl:ducklake` points. It never overwrites a catalog
- The copy holds the latest snapshot only. Values of earlier snapshots, the minimum and maximum per table, and dropped tables and macros are left out, so that it shows no value that the distributed files no longer have
- The copy is as public as the data. It includes the SQL of views and macros, which the next build uses. Views are still not distributed to readers (#37). If there are encryption keys, absolute paths or SQL that names a local directory, FDL warns and keeps no copy
- `fdl withdraw` deletes the copy with the data, since it holds the minimum and maximum of columns per file
- Datasets are still distributed as Iceberg. The copy is for those who build the dataset; readers do not use it

### 58. Owners can delete the data of old versions (2026-12-24, extends #46)

- Every version is still kept by default. A dataset that is rebuilt as a whole grows by its full size with each update, so owners can delete old data
- `fdl expire <version>...` deletes data files, profiles, the copy of the catalog and Iceberg metadata. Files that a remaining version or an unpublished commit reads are kept. The latest version cannot expire
- The version list keeps the number, with the time of deletion in `fdl:expired`. Manifests stay too, so the descriptions and the changes between versions can still be told
- `fdl withdraw` stays separate, for data that must not be public. Manifests hold the minimum and maximum of columns, so `fdl withdraw` replaces them with a record of the reason and the deleted files (#48)
- While files are being deleted, the list has `fdl:expiring` and other pushes and publications are refused. Otherwise a version could be published that uses files about to go
- FDL has no rule for when versions expire. The caller decides how long to keep them

### 59. FDL carries documents, and readers decide how to show them (2026-12-24)

- READMEs, guides, images, PDFs and other documents are distributed in the same version as the data. FDL collects, checks and carries them. Showing and searching them, and telling them from posts by users, is up to the site
- They are the dataset's `README.md` and `image`, the bodies of `.fdl.md` files, the files listed in `documents`, and what these Markdown files link to. A file that Git ignores is distributed only if `documents` lists it. `fdl check` prints every file that would be distributed
- Each file is one resource of the manifest, stored at `assets/<SHA-256>`. Versions share files with the same content. A resource with a `path` is a document, and one with `type: "table"` is a table
- `name` is the path in the dataset directory, so relative links in Markdown resolve against it without being rewritten
- `fdl:about` says what a document is about: names of schemas and tables, with an empty string for the dataset. One document can be about several tables. A file that is only linked has no `fdl:about`. `fdl:role` marks guides (`guide`) and the cover (`image`)
- Documents are part of the descriptions. Editing a document is a patch. Adding or removing one is minor. `--meta-only` commits these changes and `--data-only` keeps the documents of the latest version
- Rejected: keeping documents outside FDL. The data of an old version would come with today's explanation

### 60. A commit records the versions of the datasets it was built from (2026-12-24, extends #17, #42 and #54)

- A dataset built from others lists these upstreams, each with its name and URL, in `fdl:upstreams` of its source datapackage.json. `fdl pin` looks up the latest version of each upstream before the build and prints the URL of that version's Iceberg catalog
- The build reads the upstreams from those URLs. The recorded version is then the one that was read, even if a new version is published during the build
- `fdl commit` writes the name, URL, dataset ID, version, commit ID and hash of each upstream to the manifest. The hash allows a later check that the upstream has not been replaced. The manifest still does not contain the URL of its own host
- Each table records the upstream tables it reads. They come from `source()` in the dbt manifest, followed through other models. FDL does not parse SQL
- Upstreams belong to the data. A newer upstream version alone is nothing to commit, and it is recorded as a patch with the next change. Adding, removing or replacing an upstream, or reading other tables, is minor
- Rejected: looking up versions in `fdl commit`. The latest version after the build can differ from the one that was read
- Rejected: recording columns. dbt does not know which columns a model reads, so SQL would have to be parsed

### 61. Versions have numbers only (2026-12-24, replaces #55)

- A version is named by its semver number. FDL has no `fdl tag`, and the version list has no `fdl:tags`
- A published number never moves to other data, so a report that cites a number can always be checked against the same data
- Every reader of a dataset would have to support names, and they would only make a reference easier to read
- Rejected: keeping names in the CLI alone. A name that other readers cannot resolve is no reference

### 62. One record for each publication instead of copies of the list (2026-12-24, replaces `history/` in #34 and #42)

- `fdl publish` writes `releases/<version>.json` once and never changes it. It holds the entry of the version list, with the number, the commit ID, the time and the hash of the manifest. This is how Git keeps tags: one file for each name, and a combined file for speed
- Withdrawing and expiring add `releases/<version>.withdrawn.json` and `releases/<version>.expired.json`, which never change either
- The version list stays the only thing that decides which versions exist. The records are written after it, and the next run adds those that an interrupted run left out
- `fdl repair` makes the list again from the records. It lists the folder, so only writers can run it. Readers use the list as before
- `fdl expire` and `withdraw` stop if the list lacks anything that is recorded, so that no file of a lost version is deleted. `fdl push` and `publish` stop if a number that can come next has a record already, or if the list lost a withdrawal, so that no number is given twice and nothing withdrawn comes back. They do not list files: credentials that can only publish are not allowed to
- `fdl repair` deletes nothing. If versions had expired, it tells which command deletes what may be left of their data
- `history/` goes away
- Rejected: copies of the whole list. Someone has to choose which copy is right, and versions published after the copy are missing from it

### 63. `fdl commit` checks the declared primary keys against the data (2026-12-25, extends #29)

- A primary key is a promise that the publisher made. If a key repeats or has an empty column, the commit stops
- FDL checks only whether the data keeps what is declared. Free-form tests stay in the build, for example in dbt
- Only tables whose data, columns or key changed are read, so an unchanged table with many rows costs nothing
- A table that cannot be read here, such as one whose files are only on the host, does not stop the commit. The manifest marks it with `fdl:unchecked`, and the next commit with a change checks the key if it can read the table
- Rejected: tests written in SQL in the descriptions. That would be a second test framework next to the one of the build

### 64. Files that the columns of a table name are distributed like documents (2026-12-25, extends #59)

Some tables have a file for each row, such as a photo, a source document or map tiles.

- A column with `asset: true` holds the SHA-256 of a file in lowercase hexadecimal. The files are in `data/assets/<SHA-256>.<extension>`
- `fdl commit` reads these columns and lists each file as one resource of the manifest. Its `path` is `assets/<SHA-256>`, its `fdl:role` is `asset`, and its `fdl:about` names the tables with the column. Push, publish, expire and withdraw treat it like a document
- A file that the previous commit lists need not be in the dataset directory. A commit stops if a row names a file that is in neither place
- The files and the `asset` mark belong to the data, not to the descriptions. `--meta-only` keeps those of the latest version, and `fdl diff` shows only the change of the table
- The manifest is not split. The dataset with the most files among those checked, 2,628, adds about 1 MB to it

### 65. The latest entry point uses `overrides.prefix` (2026-12-25, replaces `overrides.uri` in #42)

- `rest/v1/config` names the latest commit in `overrides.prefix`. Push writes the responses of the pinned `rest/<ID>/v1/…` under `rest/v1/<ID>/…` too
- Reason: DuckDB 1.5 ignores `overrides.uri`, so it attached to the latest entry point but found no tables. Both 1.5 and 2.0 follow `prefix`. People who only read data should not have to move to DuckDB 2.0
- In return, a commit has about twice as many REST files (523 to 1,045 for the 423 tables of e_stat). They are small JSON files, so the storage hardly grows
- Verified: DuckDB 1.5.0, 1.5.2, 1.5.6 and 2.0.1 returned the rows of the right version from both the latest and the pinned entry point. On 1.5, tables of the schema `main` need `DEFAULT_SCHEMA 'main'` in `ATTACH`

### 66. `fdl log` and `fdl url` tell which versions there are and where to read them (2026-12-26, adds to #11)

- `fdl log` lists the published versions, the newest first, from the version list alone
- `fdl url` prints where to read a version: the Iceberg REST catalog, or the metadata of each table on a host without one. `--sql` prints the statement for DuckDB
- Reason: after publishing, people had to find the commit ID in the version list and write the `ATTACH` statement by hand. v1 has `fdl log` and `fdl url --attach` for this
- Both also take the URL of a dataset (`--from`), since most people who read a dataset have no dataset directory
- Without a version, the statement for a REST catalog follows the latest version. Lines for a folder name the files of one version, because a folder has no entry point for the latest one
- Rejected: `--attach` as in v1. A folder is read with `iceberg_scan`, not with `ATTACH`

### 67. FDL has no list of identifiers (2026-12-31, replaces the identifier list in #29)

- FDL no longer describes identifiers such as `jp.city`. Datasets define them in `entities`, and other datasets refer to these definitions with `fdl:definitions`, fixed to a version by `fdl-lock.json`
- Reason: a list inside FDL needs a release of FDL for each new identifier, and it had drifted from the lists that others keep
- An entity with only `name` and `register` tells which table lists the identifiers. It does not define the identifier, so the definition of the other dataset is still recorded
- An identifier without a definition does not stop a commit. `fdl check` lists each one once

### 68. A column has one role (2026-12-31)

- `role` in the description of a column is `entity`, `time`, `category` or `measure`. The manifest has it as `fdl:role`, with `fdl:entity` and `fdl:form` for an entity, `fdl:granularity` for a time, and `fdl:unit` and `fdl:aggregate` for a measure
- Reason: `entity` and `dimension` were two separate marks for the same question, and there was none for quantities, so a reader could not tell whether a column may be summed
- `role` can be left out if another property implies it. `dimension` is still read: `categorical` is `category`, and `time` is `time`. A column with `entity` and `dimension: categorical` is an `entity`. Any other combination of two roles is an error
- Manifests of earlier versions are read in the same way. `fdl:dimension` is no longer written
- `form: name` marks a column with the names of an entity. Readers must not join on it
- Calculations over several columns stay in `metrics`

### 69. Read tables through Iceberg (2026-12-31, revises #25 and #59)

Identify a table by `type: "table"`. Readers use the static Iceberg REST catalog to account for renamed columns and deleted rows. The descriptor records descriptions and dependencies.

### 70. No bounds for geometry, `uuid` and `binary` columns yet (2026-12-31)

- `fdl` writes no `lower` and `upper` for geometry columns. With them, `iceberg_scan` of DuckDB 1.5.5 and 1.5.6 returns no rows for `g = ST_Point(100, 30)` where one matches. DuckDB 2.0.1 returns the row, and the bounds let it skip files for conditions such as `ST_Intersects`. [geometry_bounds.py](geometry_bounds.py) shows the difference with a table of one point
- Start when FDL no longer supports readers with DuckDB 1.5, including DuckDB-Wasm. Run the script with the versions supported then, and compare conditions on several files with a full read
- `uuid` and `binary` columns have none either. DuckDB does not skip files by the bounds of a `uuid`, Icebird does. DuckDB does for `binary`. Add them when a dataset needs it

### 71. Readers pin a commit (2026-12-31, partially replaces #21 and #41)

- Decision #69 defines the table read path. This decision specifies how readers choose the endpoint
- This replaces the instruction in #21 to follow `fdl:catalog`. That field identifies the Iceberg metadata directory. Resolve a version number or range once to a live entry. Use its `fdl:commit` to connect to `<host>/rest/<commit>` for every table. Readers with that URL can skip the version list
- This replaces the exception in #41 that required readers to locate tables themselves on folder hosts. A static HTTP server serves each directory's `index.html` for listing requests. Report catalog errors without switching commits
- Published versions are read-only. Publishers can use DuckLake tables or import CSV, JSON or Parquet directly with `fdl add`. The FDL CLI freezes, uploads and publishes the package

### 72. Manage packages at dataset scope (2026-12-31, revises the manifest in #5, #25 and #69)

FDL pins tables and inputs together and manages publication and retention. Readers obtain physical table information through the pinned Iceberg catalog in #71. The FDL descriptor reuses Data Package properties without requiring table paths or a separate file inventory. It makes no claim of full Data Package compliance. Derive the catalog URL once per commit. Vocabulary, analysis, visualization and search can be used independently.

Follow the [verification criteria](package-core.md). For existing hosts see #74.

### 73. Freeze local Iceberg snapshots on commit (2026-12-31, implements part of #72)

Write an Iceberg v3 snapshot per table. Omit table `path` and file lists from the local descriptor. Compare descriptions, schemas, manifests and deletion vectors for two unpushed commits. This is a file-level comparison. Local table properties retain hashes and the sources of deletes for resuming builds. Validate the saved URI prefix, then resolve local paths under the current project root.

Push materializes Iceberg metadata with host-specific URIs.

### 74. Resolve table files through Iceberg throughout the lifecycle (2026-12-31, revises #23, #25, #59, #69 and #73)

`fdl repackage` records the latest version with a legacy descriptor as a new local commit. This lets publishers migrate unchanged datasets while keeping the original manifest and files. The commit records its source in `fdl:base` so publication fails if the latest version changes.

Read files, hashes, metrics and delete sources from legacy `fdl:files` where present and from Iceberg otherwise. Normalize both to the same in-memory table representation and keep paths and inventories out of table descriptions. Publish the frozen descriptor without table paths or file lists for new commits. Roll out this change only after production readers use Iceberg. Keep existing manifests immutable.

A build may restore a published descriptor alone. When the local catalog directory is absent, commands with a host can rebuild it from the same active publication after verifying the dataset ID, commit, hash and original descriptor bytes. Stage all tables before installing the directory. Preserve the descriptor and never replace an existing catalog.

### 75. Recover S3 writer locks

Writers record owner, acquisition time and origin and update the lock periodically. Never take over a lock because of its age. An operator must confirm that the writer has stopped and supply its UUID. Recovery uses a conditional PUT against the ETag observed before checking for activity. A partition or pause can mask a live writer, so external verification is necessary. Recovery requires neither list nor delete permissions.

On SIGINT or SIGTERM (Ctrl+C or Ctrl+Break on Windows), wait for pending writes, including a pending claim, before releasing the lock. Cancel reads and do not start new writes. Keep the ownership and ETag checks during shutdown.

### 76. Stabilize the public API before 1.0.0

Release FDL CLI 1.0.0 after one calendar month without a breaking change to the public API. Start the observation period on the publication date of 0.51.0 (2026-12-31). The earliest release date is 2027-01-31. If a breaking change ships, restart the month on its publication date. Compatible additions and fixes do not restart it.

The public API includes documented commands, options, exit codes and machine-readable output, package and lock files, version resolution, publication and recovery behavior, and the published Iceberg catalog endpoints. A change breaks compatibility if a supported invocation, reader or workflow must change to keep working. Check the documented reader contract in #72 separately from the compatibility fields still written under #74.

Before tagging 1.0.0, review changes since the start of the period and verify existing clients against published datasets. Resolve any known incompatibility and include planned breaking changes in a 0.x release before starting the final month. The date does not trigger publication. Dataset versions and schema URLs have independent lifecycles.

### 77. Write the CLI in Python (2026-12-31, replaces #22 and the binary distribution in the versioning policy)

Write the CLI as the Python package `fdl-cli` in `src/fdl` and remove the Rust implementation. One wheel runs on every platform with Python 3.11 or later, so a release no longer compiles DuckDB for five targets, and builds that already use Python can depend on the package. The commands, options, exit codes, published files and writer lock keep the contract of 0.51.0. The Rust source stays at the tag `cli-v0.51.0`.

The package writes Iceberg v3 metadata, manifests and Puffin deletion vectors itself with fastavro and pyroaring instead of the iceberg crate. Interoperability with 0.51.0 is a release condition: each command has to continue a dataset that the other one published, and a repeated push has to leave the original bytes in place. Do not mix the two while a push is incomplete, because their Avro encodings differ in size.

Costs accepted: a start-up time of about 0.4 seconds, and dependencies that are resolved at installation. Install the command in an environment of its own.

### 78. Build a DuckLake catalog from Python

Expose `fdl.build.start`, `same_contents` and `freeze` for writers that share a SQLite DuckLake catalog between processes. Keep published data and delete files on the host and write new files locally. Freeze to a separate DuckDB catalog with relative paths. The caller handles uploads, credentials and publication. The commit, host layout and reader contract are unchanged.

### 79. Mirror one published release for offline reads

`fdl mirror` selects one listed release and reuses verified objects across runs. Preserve the published descriptor and table objects. Generate separate local Iceberg metadata with local paths for offline readers, including empty tables and deleted rows. Keep the version list as the last write. The mirror is a reader cache. Moving a publishing host, updating a writer catalog and deleting old files remain outside its scope.

### 80. Edit all working tables in DuckLake

Create `.fdl/metadata.db` on first import unless the project selects an external DuckLake. Importing tables writes no file list, physical schema or field IDs into the source datapackage.json. Hold the managed catalog open read-only across the Iceberg freeze and the copy for the next edit.

Replace rows transactionally in the same table. Rename fields explicitly with ALTER TABLE. Preserve the highest issued column ID even after dropping it and compacting the editable copy. Restore carries the highest issued ID forward and stops if the working database has uncommitted changes. Readers can open a release without DuckLake.

### 81. Development releases of datasets

Start at 0.1.0 with `fdl publish --minor`. While the highest version is 0.x, even breaking changes automatically increment the minor version. Keep their severity in the diff. Publish a new commit with `--major` to reach 1.0.0. Decision #76 still governs the CLI itself.

### 82. Checkout settings

The CLI stores hosts, external DuckLake and dbt settings per checkout in `.fdl/config.json`. Supply credentials through the environment. Settings stay out of packages and locks (#82).

Run `fdl config migrate` to move `fdl:publish`, `fdl:ducklake` and `fdl:dbt`. Stop on conflicting settings. In fresh checkouts and CI, run `fdl host add`, `fdl config ducklake` and `fdl config dbt` as needed. Each new dbt configuration requires an explicit `--sql` to publish SQL.

### 83. Dataset identity and listings

Use `id` for the dataset UUID. `fdl config migrate` preserves the value of the old `fdl:id` and stops on conflicting IDs.

Set `hidden: true` in a table or schema description to omit it from listings. A hidden schema wins, followed by the table setting and then an explicit visible schema. Otherwise even undescribed tables are listed by default.

Migration preserves `fdl:undescribed` set to `hidden` locally. Run `fdl config listing --hide-undescribed` before publishing in each fresh checkout and CI job. This covers future tables too. A table guide or a column description counts. A list of column names alone does not. Use `fdl config unset listing` to restore the default. Hidden tables remain queryable.

### 84. Remove the migration command after the transition

`fdl config migrate` is a temporary command for converting existing checkouts once. Keep it out of routine builds and CI.

Check every dataset's source and regenerated descriptor for the absence of the root keys `fdl:id`, `fdl:undescribed`, `fdl:publish`, `fdl:ducklake` and `fdl:dbt`. Also verify that no source uses `fdl:dependencies` or `fdl:definitions` and no lock uses `definitions`. Once fresh checkouts build without migration and preserve UUIDs and listing visibility, remove the command, its conversion code, instructions and dedicated tests. Keep validation against obsolete source keys and support for reading previously published versions.

### 85. One dependency map

Declare both data and vocabulary packages in `dependencies`. Lock the same six fields for every input. FDL preserves column `entity` and package `entities` metadata. Consumers resolve identifiers and check for missing or conflicting definitions.

Run `fdl config migrate` to combine existing declarations and version 2 locks. Conflicting declarations or pins under one alias stop migration. Choose separate aliases and retry. Configure dependency credentials for private inputs.

### 86. Use Table Schema rdfType for column semantics

An optional `rdfType` gives the absolute URI of the [RDF class](https://datapackage.org/standard/table-schema/#rdftype) that the values identify. FDL checks URI syntax and preserves the value without fetching it. Check keys, code formats and dates before joining columns that share a class.

When a build needs a specific vocabulary release, pin the package in `dependencies` like any other input. A column can use `rdfType` without a package dependency.

Keep dataset metadata in `datapackage.json`. Use namespaced extensions in `*.fdl.yml` or `*.fdl.md` for table-specific registers and relations. This supersedes identifier declarations and role inference in #67, #68 and #85. Consumers define terms, map identifiers and check references. Preserve old releases without guessing URIs. A document-only package must explicitly list `documents` so a default README cannot mask a missing build.

### 87. Name file resources independently of their paths (revises #59 and #86)

Declare a file in the source `datapackage.json` under `resources` with a unique `name` and one relative `path`. A package can publish a file such as an analysis model and pin its dependencies without owning any tables. An explicit file or a document in `documents` is sufficient. An automatically included README alone still cannot stand in for a missing build.

Readers identify the file by name, even after a move. Commit freezes the bytes and records the original path as `fdl:sourcePath` for restore. The published `path` is `assets/<SHA-256>`. Equal contents share storage across releases. Expiration keeps files referenced by retained releases or unpublished pushed commits. Changes count as document changes for versioning. Existing guides, `documents` and row-referenced files (#64) keep their conventions.

FDL treats these files as bytes. The consuming application interprets the model and handles access to each dependency.

### 88. Verify pinned inputs without changing them

Verification requires an existing `fdl-lock.json`. Check all dependency declarations against the lock before contacting any host, then verify the pinned releases and manifest hashes. Verification never creates or updates the file.

### 89. Package identity and release selection

The first push reserves the package ID. Writers need read and conditional create access to `commits/ID`, which contains the UUID followed by a newline. Push and publish check the reservation, release list and latest active manifest for identity conflicts. Expiration leaves the reservation in place.

If a local commit is pending, `fdl publish` retries it only when the working contents match. Differences or inspection errors stop publication. Use `fdl publish COMMIT` to select the frozen contents or run `fdl commit` first to include edits. `-m` only describes a newly created commit. For a partial release with a pending commit, run `fdl commit --data-only` or `fdl commit --meta-only` first and publish the resulting ID.

Use `fdl export` for the working description. A version requires `fdl export --to HOST VERSION` or `fdl export --from URL VERSION`. An unavailable version fails without writing output.

Read table data and field IDs from DuckLake. Reject physical table paths and types in the working descriptor. Named files still take a relative path.

Persist stable three-component versions, caret and tilde ranges, the wildcard *, or comparisons against complete versions separated by commas. The CLI and JS share acceptance cases.

### 90. Keep the CLI focused on packages

This supersedes earlier CLI and listing decisions, including the temporary migration commands. Use the matching prior CLI for old checkout conversions. Keep package identity, dependency pins, named files, working tables, optional descriptions, versioning and recovery. Use `host` for lock recovery, repair and expiration. Partial selection belongs to commit. Publish an explicit commit ID to release just that selection.

Check declarations against pins locally with `check` or `list --json`. Use `install --frozen` for remote verification. Resolve a version once with `url` and return immutable endpoints as JSON even for packages without tables. Build orchestration, static HTTP serving, generated SQL, dbt integration, listing policies and interpretation of analytics or vocabulary belong outside the package manager. Keep keys, rdfType and namespaced extensions. These are breaking changes under #76.

### 91. Version segment in HTTP paths

Package names and HTTP URLs are designed separately. The CLI and the JavaScript reader keep the npm form `owner/name@1.2.0`. In a URL the version is a segment of its own, `<dataset URL>/@1.2.0/`, with the manifest, Iceberg and other interfaces below it. The dataset URL then stays a prefix of every version, and relative paths resolve inside one version.

Reserve a leading `@` for versions. Accept complete version numbers, a major version (`@1`, the newest 1.x release) and `@latest`. A connection saved in another application can use `@1` to receive updates without breaking changes. `@1.2` and named aliases are not defined.

The host layout does not change. Files stay under commit IDs and content hashes, and a gateway maps the version to a commit. A static host needs no gateway because `datapackage.json` and the commit paths remain.

Rejected: `<name>@1.2.0/`, which makes each version a sibling of the dataset, and `<name>/1.2.0/`, which can be mistaken for a file or interface name.

### 92. Separate package releases, physical tables and writer recovery

Iceberg stores field IDs, the last assigned ID, exact types and nested fields. Readers use the fixed REST catalog to recover the physical schema. The manifest retains logical field names, general types, descriptions and keys. A table-free package needs no Iceberg lookup.

Only writers need `commits/<commit>/ducklake.json`. The optional record identifies a relative catalog path, size, SHA-256 and optional base. It is outside the public manifest hash. Use a trusted store for recovery. Retain shared databases while a surviving release or pushed commit references them.

The first push conditionally creates `commits/ID` with the JSON properties `name` and `id`. A destination cannot change identity. Release numbers retain their commit assignments after expiration. Preserve this record and the release history. A registry must also reserve retired names across storage deletion and ownership transfers.

A package may contain only locked dependencies. Declare a nonempty `dependencies` map, run `fdl install`, then `fdl check`. The release may have an empty `resources` array. A pin update alone creates a new commit. Restore reinstates those pins offline. Expiration never deletes upstream data.

Changing only the local file path leaves the release unchanged if bytes, logical name and public metadata match. Removing or renaming a named file is breaking. The last committed source path remains the restore target.

### 93. Separate the public index from writer records

Use `name` alone for SemVer. `fdl log` prints version, commit ID and publication time. Expiration is public as `fdl:expired`. A surviving expired manifest indicates unfinished cleanup to the writer. This decision supersedes the older layout, publication order and compatibility rules.

The writer conditionally creates `releases/<version>.json` before updating the index. It contains the release entry and, after the first release, `previous` with the preceding version number. Writers check this chain without listing objects. Expiration first records a UTC timestamp in `releases/<version>.expired.json`, then updates the index. Keep these immutable records. `fdl host repair` verifies them against the identity reservation and active manifests and rebuilds the index. It never creates records from index entries.

Resolve `latest` once with `fdl url` or the version list. Connect to `<url>/rest/<commit>` for all tables in that release. Each package with tables has one fixed Iceberg REST catalog per commit. Packages without tables have none.

Writers require `commits/<commit>/recovery.json`. It contains `commit` and, when needed, `catalog` (saved DuckLake database), `parent`, `base`, `files` (original relative paths) and `deletes` (DuckLake delete sources). This record falls outside the manifest hash. Restore only from trusted storage. Package readers need no access to writer records.

Profiles are optional. Use `fdl commit --profile` or `fdl publish --profile -m "Update"` when creating a new commit to include column statistics and sample rows. Check the samples before publication. You cannot add profiles to a frozen commit.

Upgrade readers to support both kinds of index entries first. To retain the URL and dataset ID, stop legacy writers and use `fdl host migrate` to append the next major release (#100).

### 94. Pass the build environment to a child process

`fdl run -- COMMAND [ARGS...]` lets Python and dbt share the same workspace and pins. Reuse path resolution from `fdl add` and local checks from `fdl list --json`. Projects without declared inputs need no lock. Remote validation remains explicit through `fdl install --frozen`.

Start the command directly in the project root and propagate its exit code. Pass absolute `FDL_WORKING` and `FDL_DATA_PATH` paths, derive `FDL_DEP_<NAME>` and `_MANIFEST` URLs from the pinned commit, and expose the pinned `_VERSION`. Keep stored credentials private. Build steps and tool configuration stay outside the public protocol.

### 95. Connect DuckDB to locked inputs and the working catalog

Attach each upstream Iceberg REST catalog under its dependency alias and make the working DuckLake catalog `lake` the default destination. `fdl sql` and `fdl.connect()` use DuckDB for Python. `fdl duckdb` starts a matching external CLI. `fdl.attach_inputs(db)` adds only the inputs to an existing connection.

Verify locked dependencies against their hosts at connection time. Skip attachment for verified packages without tables. Support automatic table access over public HTTP(S). This extends decision 90 to include connection setup. DuckDB parses and executes SQL. Each project owns models, build order and dbt configuration. The publication and lock formats stay unchanged.

### 96. Run each `fdl sql` input in one transaction

A failed build must leave the working DuckLake tables as they were. For each SQL file or standard input stream, use DuckDB's parser to reject transaction control statements before running any SQL. Start a transaction, execute the input and commit only on success. On failure, roll back changes to table definitions and rows. This keeps a failed rebuild from leaving an empty table ready for publication.

External effects such as files written by `COPY` fall outside this guarantee. Users who need to set transaction boundaries can use `fdl duckdb` or a Python connection.

### 97. Make replacement and dependency changes explicit

Resolve names on add. Persist only url and version objects in declarations and lock requests. Reject stored shorthand. Block file: dependencies in HTTP(S) distributions. Preserve the commit and hash of each dataset ID and version known to the current lock across aliases. Require an exact version for a downgrade. A targeted update checks all unrelated pins against declarations before contacting any host.

Use `fdl add --replace` to overwrite a table. Missing required local files in the managed DuckLake fail check. Intentionally remote data need not be present locally.

### 98. Separate local tables from package dependencies

`fdl add FILE` and `fdl remove TABLE` edit the working DuckLake tables. `fdl install SOURCE` and `fdl uninstall NAME` edit dependency declarations and pins. The local alias defaults to the package name. Pass `--name NAME` to override it or when installing from a URL.

With no source, `fdl install` resolves new or changed declarations. Reinstalling an unchanged declaration keeps the pin. Use `fdl update` to select newer compatible versions. `fdl install --frozen` checks the existing lock against declarations and hosts without rewriting it. Use `fdl mirror` to save data for offline queries.

### 99. CLI, registry and reader contract

Use full long options. Exit codes are 0 for success, 1 for execution failure and 2 for argument syntax errors. Child commands propagate their exit status. Scripts consume JSON from list --json, url and export. CSV and JSON inference examines all rows. Identifiers and fixed-point amounts can use explicit types.

The source descriptor may omit $schema. When present it identifies FDL's schema. Validate declarations, format 2 locks and published pins according to their roles. Separate reader URLs from storage and resolve names only at the registry boundary. Keep credentials in the execution environment. Automatic SQL attachment covers public HTTP(S) tables. File-only packages need no catalog.

### 100. Preserve release history at the same URL and dataset ID

Identify historical entries by the presence of `fdl:version`. Preserve their objects and order, numbers, descriptor bytes, fixed REST endpoints and referenced files. Assign a complete new snapshot to the next `x.0.0` after the highest major ever used, counting withdrawn and expired versions. Reject historical entries after the first modern release.

Treat withdrawal and expiration as mutually exclusive. If an index entry or a deletion checkpoint shows expiration but the corresponding record is missing, stop repair before rewriting the index. Never reactivate a release by repairing it.

Require the registered UUID and SHA-256 of the original index on migration. Check historical publication records and active descriptors. Bind the original index and first commit in `commits/legacy.json` for recovery. Never reconstruct publication records from the index alone. Verification leaves existing dependency locks untouched. See the [layout specification](../docs/spec/layout.md).

### 101. Read authenticated inputs through DuckDB's Python filesystem interface

For private HTTP(S) dependencies, verify each pinned catalog and rebase its metadata into temporary storage for the connection. Expose views over DuckDB's iceberg_scan. A separate fsspec filesystem per attachment reads only listed data files by range. Public catalogs still use REST ATTACH.

Keep dependency credentials out of SQL, DuckDB secrets and published files. Resolve authentication by alias and URL at connection time. An HTTP secret's scope does not constrain every redirected request in DuckDB 2.0.1. Never follow Parquet redirects. Restrict metadata authentication to the configured prefix within the dataset. Reconnect to change credentials. Only use trusted projects and SQL.

This extends decisions 95 and 99 for fdl sql, fdl.connect() and fdl.attach_inputs(db). External DuckDB shells and dbt do not inherit this filesystem. No publication or lock format changes.

### 102. Read authenticated inputs from the DuckDB CLI and dbt

dbt calls `fdl.attach_inputs(db)` on its Python connection. The separate DuckDB CLI process cannot share the Python filesystem, so FDL issues a random loopback URL for each verified file. FDL reuses the authentication and range checks from decision 101 and stops serving files when the shell exits. The package format stays unchanged.

### 103. Publish a file index as an Iceberg table

Reserve `fdl.resources` for indexed files. Its primary key is `name` (string). Store `path` (string, relative to the package root), `mediatype` (string), `bytes` (long) and `hash` (string). The path must be `assets/<lowercase SHA-256>` and the hash must be `sha256:<same digest>`. Never resolve an arbitrary URL from this table. Resolve foreign keys against visible rows in the same snapshot.

Import an explicit file, a directory or the relative paths selected from a working table with `fdl add --files`. Rerun with `--replace` for new contents. A source path is not a subscription. Restore recovers the names, the working table and the immutable file cache. It does not overwrite the original input directory. A row in a retained release or unpublished push protects the object. Reject an unreadable index before deletion.

Use `resources` for schema and table file lists. Keep README discovery and named package files (#87) so a package of just files can stay table-free. Reject duplicate names. Existing published file entries remain readable. Convert old asset columns to ordinary references before building again. This changes the writer contract (#76).

### 104. Publish through token-authenticated S3 gateways

`fdl host add --gateway OWNER/DATASET` resolves the registry once and stores the dataset URL for reads and writes. Gateways support path-style S3 conditional writes, including writer locks, with a scoped token. No AWS signing keys or extra package fields are required.

A retry with a commit ID can finish a single matching immediate successor from its immutable release record. A retry of the latest version submits the identical index under its ETag so the gateway can retry downstream registration. An equal index alone does not prove registration succeeded.

### 105. Offer an optional pinned DuckLake catalog

On the first push or publish, `--ducklake` builds `catalog/<commit>/metadata.db` before the public descriptor. Copy the current snapshot into the extension’s standard schema, omitting writer settings and commit messages. Share data Parquet with Iceberg and retain DuckLake delete files through existing recovery references. Compare SQL definitions in writer catalogs and treat definition-only edits as patches. A diff against an arbitrary URL never opens recovery databases. Expire the database with its pinned catalog.

### 106. Pin the DuckLake reader format

Reader catalogs use DuckDB v1.5.0 storage and DuckLake 1.0. With the default extension, readers need DuckDB 1.5.2 or later. Keep the recovery catalog in its original format. Reject nested schemas when projecting 1.1. Continue to omit tags and discard row group counts and unverified bounds. Once the descriptor exists, fail a retry against an incompatible database and leave it intact.

## Open questions

- Partition specs of DuckLake tables
- Whether to split a DuckDB-free core library out of the CLI
- Publishing the FDL profile named by `$schema`
- The command that deletes unreferenced files
- Whether `fdl export --site` is needed
- The name of the command that rewrites URLs in a copied folder, and moving a host to a new URL on the same storage, which needs a catalog directory per URL
- Separating file import and its DuckDB dependency
