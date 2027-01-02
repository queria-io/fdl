---
title: Distribute files with a package
description: Publish named files, guides and files referenced by individual rows.
---

Choose how readers will find a file.

| What the file describes | Where to declare it |
| --- | --- |
| A reusable model, script or data dictionary | `resources` in `datapackage.json`, with a stable name |
| Instructions or background material for people | A README, a Markdown link or `documents` |
| One record, such as a park entrance | A column marked `asset: true` in the table description |

A package can contain just a named file. With no tables, dependencies or explicitly declared files, a README alone is insufficient for a commit.

## Named files

To distribute an analysis model that uses [other datasets](/using/install), you can publish the model and its pinned inputs without creating any tables. Put the model in `semantic/financials.ossie.yml` and add this entry to the `datapackage.json` created by `fdl init`. Keep the dataset's `id`, `name` and `dependencies`.

```json
{
  "resources": [
    { "name": "financials", "path": "semantic/financials.ossie.yml" }
  ]
}
```

- Give each file a unique `name` matching `[a-z0-9_][a-z0-9_.-]*`. Readers can keep using `financials` when you move the file and update `path`.
- Use one path relative to the dataset directory. Declare the file once, either in `resources` or in `documents`. Keep it out of `tables/` and hidden directories. Hidden files, symlinks and the root files `README.md`, `datapackage.json` and `fdl-lock.json` are reserved or excluded.
- Optionally supply `title`, `description`, `format` and `mediatype` as nonempty strings. FDL copies the file as bytes. Use the model's own tools to check its contents.

After adding the dependencies and configuring a host, publish the package as usual.

```sh
fdl install
fdl check
fdl commit -m "Add the financial model"
fdl push
fdl publish
```

A guide can link to the file with a relative path such as `[Model](semantic/financials.ossie.yml)` in the root `README.md`. Explicitly listed files are distributed even if Git ignores them. The [commit manifest](/spec/package#named-file-resources) exposes the original relative path as well as the file. Check both before publishing. Use `fdl diff` to compare changes by name.

Changing only the local file path leaves the release unchanged if bytes, logical name and public metadata match. Removing or renaming a named file is breaking. The last committed source path remains the restore target.

A package may contain only locked dependencies. Declare a nonempty `dependencies` map, run `fdl install`, then `fdl check`. The release may have an empty `resources` array. A pin update alone creates a new commit. Restore reinstates those pins offline. Expiration never deletes upstream data.

## Documents

FDL distributes these files with the data, as resources of the commit manifest:

- `README.md` in the dataset directory, the guide to the dataset
- the Markdown body of a `*.fdl.md` file
- the translations of these guides
- the files listed in `documents` of the dataset, a schema or a table, and the `image` of the dataset
- the files in the dataset directory that these Markdown files link to

`fdl check` prints every document that the next commit would distribute. Look through the list before you publish. FDL distributes documents as they are: a page of your own that shows Markdown, HTML or SVG from a dataset has to sanitize it.

### Translations of guides

Write a guide in the dataset's `language`. To translate it, put a file beside it with the BCP 47 language tag before `.md`:

```
README.md              the guide to the dataset
README.ja.md           its Japanese translation
docs/sales.fdl.md      the description of main.sales, with the guide as its body
docs/sales.fdl.ja.md   the Japanese translation of that guide
```

The tag starts with a language of two letters, so `README.old.md` is not a translation. A translation of a `*.fdl.md` file holds the text of the guide only, without front matter. A translation that Git ignores is left out with a warning.

Translations are optional. Readers show the guide where a language has no translation.

```sh
fdl check
```

```
document README.ja.md (ja of README.md)
document README.md
document docs/sales.fdl.ja.md (ja of docs/sales.fdl.md)
document docs/sales.fdl.md
descriptions checked
```

## Attach a file to each row

This example publishes a park entrance and a text file with directions. Start in an empty folder with FDL and `shasum`.

If Git’s `user.name` is unset, set the environment variable `FDL_AUTHOR_NAME` to the name you want to publish.

### Prepare the file

An asset column holds the SHA-256 hash of a file in lowercase hexadecimal. Put the file in `data/assets/` with the hash as its name, followed by its extension. Keep the hash in the same shell for the next steps.

```sh
mkdir parks && cd parks
fdl init
mkdir -p data/assets
echo 'Use the north gate.' > directions.txt
hash=$(shasum -a 256 directions.txt | cut -d ' ' -f 1)
cp directions.txt "data/assets/$hash.txt"
```

### Make a geometry column

Write the location as a `GEOMETRY` column in Parquet. The second column holds the hash of the directions.

```sh
echo "
COPY (SELECT 'POINT (1 2)'::GEOMETRY AS shape, '$hash' AS directions)
TO 'entrances.parquet' (FORMAT PARQUET, GEOPARQUET_VERSION 'BOTH');
" | fdl sql -
fdl add entrances.parquet
```

`fdl add` prints `any` for `shape`. Iceberg records the exact `geometry` type. FDL publishes top-level geometry columns from `fdl add` and DuckLake as Iceberg v3 geometry. FDL reads the coordinate reference system (CRS) from the Parquet `GEOMETRY` annotation and keeps the coordinates as written. The default CRS is `OGC:CRS84` (longitude, latitude). Use the same CRS across all files for a column.

### Mark the asset column and publish

Save this as `entrances.fdl.yml` in `parks`:

```yaml
table: main.entrances
columns:
  - name: directions
    asset: true
```

```sh
fdl host add ../parks-site --url http://localhost:8471/
fdl commit
fdl publish
cat "../parks-site/assets/$hash"
```

The last command prints `Use the north gate.` Readers can get the file at `assets/<hash>` under the host URL. Each file appears once in the commit manifest with `fdl:role` set to `asset`. Its `fdl:about` lists the tables that refer to it.

`fdl commit` checks new files against their hashes and skips files that no row names. It can reuse files from the previous commit. A missing new file stops the commit.


Read the point and its file hash in the working table.

```sh
echo 'SELECT ST_AsText(shape), directions FROM main.entrances' | fdl sql -
```

Expect `POINT (1 2)` and the SHA-256 of `directions.txt`. To query the [published package](/using/sql), serve the output folder over HTTP with Range support.
