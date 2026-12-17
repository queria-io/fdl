---
title: Build a table from CSV
---

Start with a new project alongside `coffee_shop/`. This example preserves leading zeros in postal codes.

## Create a project

```sh
fdl init places
```

FDL creates a directory with three files.

```text
places/
├── datapackage.json
├── README.md
└── .gitignore
```

Describe the dataset in `README.md`. The `.gitignore` file excludes the working directory `.fdl/` and generated files in `dist/` and `site/` from Git.

[datapackage.json](/reference/project) contains the dataset name, the initial version and an empty list of resources.

```json
{
  "name": "places",
  "version": "1.0.0",
  "resources": []
}
```

To use an existing directory, run [`fdl init`](/reference/cli#fdl-init) inside it without arguments. FDL uses the directory name as the dataset name. Skip `cd places` in the next step.

This draft is not yet a Data Package 2.0 descriptor. When you add the first CSV, `fdl add` sets `$schema` to the [2.0 profile](https://datapackage.org/profiles/2.0/datapackage.json) and records the input in `resources`.

## Add a table

Enter the project and create a directory for the CSV file.

```sh
cd places
mkdir data
```

Save these three lines as `data/places.csv` in a text editor.

```csv
postal_code,town
0012345,East
0012345,West
```

Give the table the name `main.places`. Set the postal code type to `string` to keep the leading zeros.

```sh
fdl add data/places.csv --table main.places --type postal_code=string
```

## Build and query

```sh
fdl build
fdl preview
```

Open the printed URL in your browser and run this query in the SQL editor.

```sql
SELECT town FROM main.places WHERE postal_code = '0012345' ORDER BY town
```

Both towns share the same postal code. The query returns two rows.

```text
town
East
West
```

Stop the preview with Ctrl+C in your terminal.

## What to do next

The local dataset is in `dist/`. If you edit the CSV, run `fdl build` again to see the changes.

- [Describe the table and its columns](/guides/metadata).
- [Share the release](/guides/share).
- [Use an existing dbt project](/guides/dbt) with its own Python environment.
