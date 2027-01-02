---
title: Data package
description: Source declarations and immutable snapshots of tables, named files and dependencies.
---

A package groups tables, files and pinned inputs under one permanent ID. One release fixes the entire set. A package may contain only named files and dependencies, with no tables.

## Three files with different jobs

| File | Purpose |
| --- | --- |
| Project `datapackage.json` | Declares identity, metadata, dependency ranges and named files. |
| Hosted `datapackage.json` | Lists releases and points to immutable descriptors. |
| Hosted `datapackage-<commit>.json` | Describes the contents and exact inputs of a snapshot. |

## Source declaration

Keep the UUID assigned by `fdl init`. The minimum source fields are `name` and `id`. This example adds a file named `guide` and a dependency named `rates`.

```json
{
  "name": "report",
  "id": "019a3c4e-0000-7000-8000-000000000001",
  "resources": [{"name": "guide", "path": "notes/guide.md"}],
  "dependencies": {
    "rates": {"url": "https://data.example.org/rates/", "version": "^1.0.0"}
  }
}
```

File paths are relative to the project root. FDL discovers tables in the working catalog. Keep exact input versions in the [lockfile](/spec/dependencies) and optional table descriptions in [metadata files](/spec/metadata). Readers follow the [host layout](/spec/layout) to locate published tables.

## Commit manifests

The commit manifest sits at the host root. Resolve relative paths for resources from this root.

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

Look up a [named file](/creating/resources) by `name` and resolve its `path` relative to the package root. Identical files share one object.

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

### Guides and indexed files

The Iceberg table `fdl.resources` created by `fdl add --files` has a primary key `name`, a host-relative `path`, `mediatype`, `bytes` and a `hash` prefixed with `sha256:`. The manifest lists the table once and omits individual entries for its rows.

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
- `fdl:role` is `guide` or `image`.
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
