---
title: Distribute files with a package
description: Publish named files, guides and files referenced by individual rows.
---

Choose how readers will find a file.

| What the file describes | Where to declare it |
| --- | --- |
| A reusable model, script or data dictionary | `resources` in `datapackage.json`, with a stable name |
| Instructions or background material for people | A README, a Markdown link or `resources` |
| One record, such as a park entrance | A foreign key to `fdl.resources.name` |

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
- Use one path relative to the dataset directory. Declare the file once. Keep it out of `tables/` and hidden directories. Hidden files, symlinks and the root files `README.md`, `datapackage.json` and `fdl-lock.json` are reserved or excluded.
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
- files listed in a schema or table description, for example `resources: [guide.pdf, report.md]`, and the dataset `image`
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

## Refer to files from rows

`fdl add --files` saves the files and records their names and locations in the working table `fdl.resources`. Try this example in an empty directory.

```sh
fdl init --name parks
mkdir directions
echo 'Use the north gate.' > directions/north.txt
fdl add --files directions --as guides
echo "CREATE TABLE entrances AS SELECT 1 AS id, 'guides/north.txt' AS guide" | fdl sql -
```

Save this as `entrances.fdl.yml`. The commit will fail if a referenced name is missing.

```yaml
table: main.entrances
foreign_keys:
  - fields: [guide]
    reference: {resource: fdl.resources, fields: [name]}
```

```sh
fdl commit -m "Add directions"
echo "SELECT e.id, f.path, f.mediatype, f.bytes, f.hash FROM main.entrances e JOIN fdl.resources f ON e.guide = f.name" | fdl sql -
```

After publication, read both tables from the same version of the Iceberg catalog. Resolve `path` against the host root. Check the media type and contents before displaying a file.

## Select files

- A single file defaults to its filename. Use `fdl add --files report.pdf --as original` to choose another name.
- A directory selects all files recursively, even files ignored by Git. Prepare a directory containing only files you want to publish. Names are relative paths with an optional `--as` prefix. Hidden files and symbolic links stop the import.
- Given an existing table, run `fdl add --files downloads --from main.publications --column object_key` to select only the relative paths in a text column. FDL skips nulls, reads each distinct path once and leaves the source table unchanged. Add a foreign key as above to validate future references.
- If an input changes after import, repeat the command with `--replace`. Files omitted from a later import retain their names. Run `fdl remove --files guides/north.txt` to remove one name and update any rows referencing it. The original file and published versions remain intact.
