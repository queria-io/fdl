---
title: Describe tables and columns
---

In [Build a table from CSV](/guides/csv), East and West share a postal code in `main.places`. Add a note to `postal_code` so readers know the code alone cannot identify a town.

## Create a description file

Run this command in `places/`. If the preview is running, stop it with Ctrl+C first.

```sh
fdl docs init main.places
```

[`fdl docs init`](/reference/cli#fdl-docs) creates `main/places.fdl.yml` from the working table’s column definitions and existing comments. If there is no working table, it uses the current commit.

Omit the table name to generate files for all tables that lack descriptions. Existing `.fdl.yml` and `.fdl.md` files stay intact.

## Describe the table and its columns

Edit `main/places.fdl.yml` as shown below. Use the table’s `description` to explain what one row represents. Column descriptions can explain how to interpret values and what to watch for when aggregating them.

```yaml
name: places
title: Towns
description: One row per town.
columns:
  - name: postal_code
    title: Postal code
    description: A seven-digit string including leading zeros. Multiple towns can share a postal code.
  - name: town
    title: Town name
```

The directory name supplies the schema `main`, so the file uses `places` for `name`. The `title` fields supply display labels. Your SQL still uses `main.places` and `postal_code`.

## Validate and save the descriptions

```sh
fdl docs validate
```

`fdl docs validate` checks table and column names against their definitions and detects duplicate or conflicting entries. Resolve any errors before continuing.

```sh
fdl commit
fdl preview
```

`fdl commit` saves a new commit with the descriptions. It reuses data files when only descriptions changed. If you also edited input files, the commit includes those changes.

Open the URL printed by `fdl preview` and select `main.places` in the [catalog](/reference/catalog). Check the description of `postal_code`, then stop the preview with Ctrl+C.

The descriptions also appear in `dist/datapackage.json`. Earlier releases stay unchanged. To share the updated descriptions, [tag and distribute](/guides/share) the new commit.

## Other ways to write descriptions

### Edit datapackage.json directly

You can add column descriptions to the project’s [datapackage.json](/reference/project). Find the `postal_code` entry in `schema.fields` for `main.places` and add `title` and `description`.

```json
{
  "name": "postal_code",
  "type": "string",
  "title": "Postal code",
  "description": "A seven-digit string including leading zeros. Multiple towns can share a postal code."
}
```

If you supply the same field in both JSON and YAML, the values must match or validation fails.

### Include examples in Markdown

For longer notes and examples, rename `main/places.fdl.yml` to `main/places.fdl.md` and enclose the same YAML between the opening delimiters. Only one of these files can exist for a given table.

```markdown
---
name: places
title: Towns
description: One row per town.
columns:
  - name: postal_code
    title: Postal code
    description: A seven-digit string including leading zeros. Multiple towns can share a postal code.
  - name: town
    title: Town name
---

# Look up a town by postal code

If a postal code matches several towns, check the town name before selecting a row.
```

The body becomes `docs/main/places.md` in the release. For either format, run `fdl docs validate` and `fdl commit` after editing.

To reuse descriptions from [dbt](/integrations/dbt) or another tool, convert them to table files in a [build script](/guides/scripts). Run `fdl build` to execute the script. `fdl commit` skips scripts.

## What to document

- Credit contributors, identify sources and state licenses for the dataset. Record any table-specific sources or terms on the table.
- Distinguish intended coverage from the records available. For example, note missing regions in a nationwide survey. [Sample rows](/reference/profiles) alone cannot establish coverage.
- Document units, missing values and join conditions. A column with repeated values, such as the postal code in this example, cannot serve as a primary key on its own.
