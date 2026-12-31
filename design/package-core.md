# Dataset packages and pinned tables

[日本語](package-core.ja.md) · [Decision 72](decisions.md) · [Reader design](https://github.com/queria-io/fdl-js)

## Scope

This is the target of the redesign. The [v2 specification](https://github.com/queria-io/fdl/blob/b7216cd3e0066a808aca41e17c3303aa895794e0/docs/spec/layout.md) describes the layout at that revision. At b7216cd the writer creates Iceberg metadata on push and the CLI still needs `fdl:files`. Do not remove it from existing packages in place.

FDL makes one release out of related tables, documents and locked inputs. It owns version selection, consistency between tables, reproducible input selection and retention. Vocabulary, analytical conventions, visualization and search can each use a resolved package independently. A plain Iceberg reader needs none of them.

## Reader contract

1. Resolve the root and selector once to a live release and its commit. An explicit expired version fails. A new resolution may pick up a newer release. A pinned connection cannot.
2. Use `<root>/rest/<commit>` for every table. The CLI can print this address once. Do not repeat it in table paths. The base URL identifies a catalog containing multiple tables. Each table has its own snapshot ID.
3. Let the catalog supply namespaces, tables and metadata. Use Iceberg for schema, field IDs, data and delete files, bounds and counts. Missing metadata is an error. Empty tables have a schema. Never fall back to a raw file list or a different commit.
4. Fetch a description only when needed. Associate descriptions and logical constraints with qualified table names. Verify the commit before combining results. The description can reuse Data Package terms. A table may be described simply as follows.

```json
{"name":"main.sales","type":"table","description":"Sales by region"}
```

The logical entry has no table path or file list. It does not meet the [Data Resource](https://datapackage.org/standard/data-resource/) requirement for path or data. Do not advertise full Data Package 2.0 compliance. Document paths and release references have different jobs and stay usable. If a consumer needs a portable tabular export, materialize the visible rows with the current schema and validate both the descriptor and its data. A metadata JSON file cannot substitute for the rows.

## Publisher contract and remaining work

- Freeze local Iceberg snapshots before advancing the local commit pointer. In-memory inputs are temporary. Do not introduce a second persistent inventory or rely on a legacy reader. Carry the highest assigned column ID across drops, nested changes and restores.
- Stage host-specific absolute URLs for Iceberg v3, including references in deletion vectors. Rebuild lengths and offsets. Verify local and remote content, including files already on the host. A file size or ETag alone cannot establish content identity.
- Compare data and per-file deleted positions independently of host or commit-specific URLs. Test equal-size substitutions and changes to the deleted positions with identical counts. Treat absent metrics as unknown. Check keys and compute optional profiles on visible rows.
- Publish only complete packages with a conditional index update. Keep pushed and published states distinct. Lock direct input identities, versions, commits and hashes. Keep credentials out of published files and locks.
- A restore must survive expiration of its source. Protect unpublished and shared objects, documents, assets and files needed by saved builder catalogs. Reject unreadable, unsupported or out-of-scope references before deleting anything. Protect against concurrent publication. Persist completion of shared-object cleanup before removing catalog metadata. Test interrupted cleanup, repair and resume.
- Before changing the writer, decide how the new format is identified, how to verify content across hosts and how to treat table renames. Existing hosts need a separate rollout plan. No in-place conversion or dual reader is required by this design.

## First acceptance test

Publish two local releases with an ordinary table, a typed empty table and a table with deleted rows. Resolve the first release before publishing the second. A fresh resolution must see the second release. With the version list and package descriptions offline, verify both pinned URLs with two independent Iceberg clients. Compare values, column types and deleted rows. When a table response disappears, reading it must fail even if its Parquet files are accessible.

A passing test cannot prove that the writer works without the old inventory. The next implementation step is to run commit, diff, push and restore from frozen local Iceberg metadata with no table inventory in the description.
