# Dataset packages and pinned tables

Files imported with `fdl add --files` are discoverable in the Iceberg table `fdl.resources` (#103). Reference its `name` with a foreign key. Its live rows and explicit file resources jointly define which objects a version retains.

[日本語](package-core.ja.md) · [Decision 72](decisions.md) · [Reader design](https://github.com/queria-io/fdl-js)

DuckLake owns working tables. `fdl add` imports CSV, JSON and Parquet into that catalog. Each commit freezes Iceberg metadata (#80).

For authenticated dependencies, the Python connection uses DuckDB's Iceberg scanner and scoped HTTP range reads (decision 101). dbt uses that connection and the external CLI reads the same ranges over loopback (decision 102).

The CLI stores only hosts and the external DuckLake input in `.fdl/config.json`. Keep credentials separate. Use `id` for package identity. Catalog listing policies and build tool settings belong to the consuming tools (#90).

Declare both data and vocabulary packages in `dependencies`. Lock the same six fields for every input. Use `rdfType` for column class URIs. Distribute vocabulary files as named resources. Consumers resolve identifiers and check for missing or conflicting definitions.

`fdl run` passes DuckLake paths and locked inputs to a child process. Projects own build steps and tool configuration (decision 94).

`fdl.connect()` and `fdl sql` connect DuckDB to the locked inputs and working catalog. `fdl.attach_inputs(db)` adds only the inputs to an existing connection (decision 95).

Persist dependencies as URL and version objects. Preserve pinned release identity. Table replacement requires `--replace` (decision 97).

## Scope

The [layout](../docs/spec/layout.md) and decision 74 use Iceberg to track table files both locally and on the host.

FDL makes one release out of related tables, documents and locked inputs. It owns version selection, consistency between tables, reproducible input selection and retention. Vocabulary, analytical conventions, visualization and search can each use a resolved package independently. A plain Iceberg reader needs none of them.

Read table data and field IDs from DuckLake. Reject physical table paths and types in the working descriptor. Named files still take a relative path.

The first push conditionally creates `commits/ID` with the JSON properties `name` and `id`. A destination cannot change identity. Release numbers retain their commit assignments after expiration. Preserve this record and the release history. A registry must also reserve retired names across storage deletion and ownership transfers.

Writers require `commits/<commit>/recovery.json`. It contains `commit` and, when needed, `catalog` (saved DuckLake database), `parent`, `base`, `files` (original relative paths) and `deletes` (DuckLake delete sources). This record falls outside the manifest hash. Restore only from trusted storage. Package readers need no access to writer records.

The writer conditionally creates `releases/<version>.json` before updating the index. It contains the release entry and, after the first release, `previous` with the preceding version number. Writers check this chain without listing objects. Expiration first records a UTC timestamp in `releases/<version>.expired.json`, then updates the index. Keep these immutable records. `fdl host repair` verifies them against the identity reservation and active manifests and rebuilds the index. It never creates records from index entries.

Profiles are optional. Use `fdl commit --profile` or `fdl publish --profile -m "Update"` when creating a new commit to include column statistics and sample rows. Check the samples before publication. You cannot add profiles to a frozen commit.

A package may contain only locked dependencies. Declare a nonempty `dependencies` map, run `fdl install`, then `fdl check`. The release may have an empty `resources` array. A pin update alone creates a new commit. Restore reinstates those pins offline. Expiration never deletes upstream data.

## Reader contract

1. Resolve the root and selector once to a live release and its commit. An explicit expired version fails. A new resolution may pick up a newer release. A pinned connection cannot.
2. Use `<root>/rest/<commit>` for every table. The CLI can print this address once. Do not repeat it in table paths. The base URL identifies a catalog containing multiple tables. Each table has its own snapshot ID.
3. Let the catalog supply namespaces, tables and metadata. Use Iceberg for schema, field IDs, data and delete files, bounds and counts. Missing metadata is an error. Empty tables have a schema. Never fall back to a raw file list or a different commit.
4. Fetch a description only when needed. Associate descriptions and logical constraints with qualified table names. Verify the commit before combining results. The description can reuse Data Package terms. A table may be described simply as follows.

```json
{"name":"main.sales","type":"table","format":"parquet","description":"Sales by region","schema":{"fields":[{"name":"region","type":"string"}]}}
```

The logical entry has no table path or file list. It does not meet the [Data Resource](https://datapackage.org/standard/data-resource/) requirement for path or data. Do not advertise full Data Package 2.0 compliance. Document paths and release references have different jobs and stay usable. If a consumer needs a portable tabular export, materialize the visible rows with the current schema and validate both the descriptor and its data. A metadata JSON file cannot substitute for the rows.

For a named file (#87), find its `name` in the pinned commit's `resources` and resolve `path` from the package root. Check the bytes against `hash`. The author uses `recovery.json` to restore the file. A package with only files and locked inputs needs no table lookup.

Offline readers can use the local Iceberg metadata from `fdl mirror` (#79). Copy the original files and keep the local references separate from the published metadata. Timing and version selection follow the same single-release contract.

## Publisher contract and remaining work

- Freeze local Iceberg snapshots before advancing the local commit pointer. In-memory inputs are temporary. Do not introduce a second persistent inventory or rely on a legacy reader. Carry the highest assigned column ID across drops, nested changes and restores.
- Stage host-specific absolute URLs for Iceberg v3, including references in deletion vectors. Rebuild lengths and offsets. Verify local and remote content, including files already on the host. A file size or ETag alone cannot establish content identity.
- Compare data and per-file deleted positions independently of host or commit-specific URLs. Test equal-size substitutions and changes to the deleted positions with identical counts. Treat absent metrics as unknown. Check keys and compute optional profiles on visible rows.
- Publish only complete packages with a conditional index update. Keep pushed and published states distinct. Lock direct input identities, versions, commits and hashes. Keep credentials out of published files and locks.
- A restore must survive expiration of its source. Protect unpublished and shared objects, documents, assets and files needed by saved builder catalogs. Reject unreadable, unsupported or out-of-scope references before deleting anything. Protect against concurrent publication. Persist completion of shared-object cleanup before removing catalog metadata. Test interrupted cleanup, repair and resume.
- Upgrade readers to support both kinds of index entries first. To retain the URL and dataset ID, stop legacy writers and use `fdl host migrate` to append the next major release (#100).

## First acceptance test

Run the [two-release test](../tools/pinned-catalog/README.md) after changes to table access. It exercises local distribution and resolution. CLI tests cover commit, restoration and expiration.

## Offer an optional pinned DuckLake catalog (#105)

On the first push or publish, `--ducklake` builds `catalog/<commit>/metadata.db` before the public descriptor. Reader catalogs use DuckDB v1.5.0 storage and DuckLake 1.0. With the default extension, readers need DuckDB 1.5.2 or later.
