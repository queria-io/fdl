---
title: Layout
description: The files that FDL writes to a host, and which of them readers start from.
---

A host is a prefix of a bucket or a folder, served over HTTP. This page lists the files under it. The format can still change between preview releases.

| Path | Contents |
| --- | --- |
| `datapackage.json` | the version list |
| `releases/<version>.json` | one record per publication |
| `commits/<commit>.json` | the commit manifest |
| `commits/<commit>.db` | a copy of the DuckLake catalog, if the dataset has one |
| `commits/HEAD` | the commit whose DuckLake catalog was pushed last |
| `catalog/<commit>/<schema>.<table>/metadata/` | Iceberg metadata of one table |
| `rest/v1/config` | Iceberg REST catalog: points at the latest version |
| `rest/v1/<commit>/…` | REST responses for readers of the latest version |
| `rest/<commit>/v1/…` | REST responses for readers of one commit |
| `tables/…` | data files |
| `assets/<SHA-256>` | documents and files that tables name |
| `profiles/<SHA-256>.json` | a summary of one table |
| `index.html` | a page for people, in local folders only |

`<commit>` is a UUIDv7. A version number such as `1.2.0` is a label that the version list gives to a commit.

## The version list

`datapackage.json` at the root is a [Data Package](https://datapackage.org/) whose resources are the published versions. Readers start here.

```json
{
  "name": "shop",
  "profile": "data-package-catalog",
  "resources": [
    {
      "name": "1.0.0",
      "profile": "data-package",
      "format": "json",
      "path": "commits/<commit>.json",
      "hash": "sha256:<SHA-256 of the manifest>",
      "fdl:version": "1.0.0",
      "fdl:commit": "<commit>",
      "fdl:catalog": "catalog/<commit>/"
    }
  ]
}
```

- The latest version is the one with the highest number
- Each entry includes `created`, `fdl:author` and `fdl:published`. It includes `fdl:message` if the author supplied a message and `fdl:restored` for a restore
- `fdl:expired` and `fdl:withdrawn` mark versions whose data was deleted. Their numbers are not used again

Keep the version list, `rest/v1/config` and everything under `commits/` in caches for at most a minute. FDL updates the list, the config and `commits/HEAD`. A withdrawal replaces the affected manifests. In a local folder, FDL also updates the `index.html` it generates for the latest version. Other published files are written once.

## Publication records

`releases/<version>.json` holds the entry of the version list as it was published. A record never changes. `fdl expire` and `fdl withdraw` add `releases/<version>.expired.json` and `releases/<version>.withdrawn.json`. `fdl repair` makes the version list again from these records. Readers do not need them.

## Commit manifests

`commits/<commit>.json` is a Data Package that describes one commit: the dataset's title, description and licenses at the root, schemas in `fdl:schemas`, and one resource per table and per document.

A table resource is named `<schema>.<table>`. A table that `fdl add` imported into the schema `main` is named by the table name alone. A table resource has the columns in `schema.fields`, the data files in `fdl:files` and, when available, a reference to its profile in `fdl:profile`. Paths are relative to the dataset root. Each file has `path`, `bytes` and, when FDL could read it, `hash`.

A document resource has a `path` under `assets/` instead of `fdl:files`:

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

`fdl:about` lists the schemas and tables that the document describes, with an empty string for the dataset. `fdl:role` is `guide`, `image` or `asset`. A translation of a guide has neither. It names the guide in `fdl:translationOf` and its language, as a BCP 47 tag, in `fdl:language`. The guide itself is in the dataset's `language`.

Other properties of a manifest:

| Property | Content |
| --- | --- |
| `fdl:id` | The permanent ID of the dataset |
| `fdl:commit` | The ID of this commit |
| `created`, `fdl:author`, `fdl:message` | Time, author and message of the commit |
| `fdl:gitHead` | The Git commit that was checked out, if any |
| `fdl:restored` | The commit whose content was restored, if any |
| `fdl:base` | The commit that the other part was taken from, for `--data-only` and `--meta-only` |
| `fdl:ducklakeCatalog` | The copy of the DuckLake catalog, if the dataset has one |
| `fdl:upstreams` | The versions of the datasets that the data was built from, if any |
| `fdl:definitions` | Versions of datasets that define identifiers and the names used from each |

After `fdl withdraw`, the manifest of a withdrawn version is replaced by a record of the reason and of the deleted paths (`fdl:deleted`).

## Iceberg metadata

For every table of a commit, `fdl push` writes Iceberg v3 metadata at `catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json`. It names the data files by their full URL under the host's reader URL, so the files must be served from that URL.

`fdl push` also writes a static Iceberg REST catalog: the responses for listing and loading namespaces and tables, under `rest/<commit>/v1/` and `rest/v1/<commit>/`. `fdl publish` writes `rest/v1/config`, whose `overrides.prefix` is the commit ID of the latest version.

In a local folder, `namespaces` cannot be both a file and a directory, so the listings are `index.html` files in each directory, such as `namespaces/index.html`. They hold the same JSON. The web server has to answer a request for a directory with its `index.html`, directly or after a redirect that adds the slash.

## Data files

Data files stay where they were written and are never rewritten. Versions share the files that did not change. A table imported with `fdl add` has its file under `tables/`. For a DuckLake dataset, the files are where DuckLake wrote them, under the path that `fdl:ducklake` names.

## What the host must do

- Serve the files under the reader URL with HTTP GET and Range requests
- For writing: read, write and conditional PUT. `fdl repair` needs list access, and `fdl expire` and `fdl withdraw` need list and delete access
- On Amazon S3, `fdl push` and `fdl publish` need list access too, because S3 answers 403 instead of 404 for a missing file without it

## Keys in the commit manifest

A table can declare a primary key in `primary_key`, unique column sets in `schema.uniqueKeys` and references in `schema.foreignKeys`. Each reference pairs its `fields` with `reference.fields` in order. Its `reference.resource` names a table in this commit. Omit the resource for a self-reference. The referenced columns must form a primary or unique key.

A primary key rejects nulls. For a unique or foreign key, a row with any null key component is skipped. A non-null foreign key must have a matching row. If `fdl:unchecked` contains `primary_key`, `unique_keys` or `foreign_keys`, readers cannot assume that the corresponding constraints hold.

Tables with unique or foreign keys record an empty `fdl:unchecked` array when all checks pass. Older manifests without this array may have copied these properties without verifying them. A change to either table requires a fresh reference check. When one table is local and the other is only on the host, FDL marks the foreign keys unchecked.
