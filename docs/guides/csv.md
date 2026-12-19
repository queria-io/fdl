---
title: Build a table from CSV
---

Create a table called `main.places` from a CSV of postal codes and town names. Read postal codes as strings to preserve leading zeros.

## Create a project

Start in a directory with no file or folder named `places`. If you are in the [sample project](/guides/create) directory `coffee_shop/`, run `cd ..` first.

```sh
fdl init places
cd places
mkdir data
```

`fdl init places` creates `datapackage.json`, `README.md` and `.gitignore` in `places/`. To use an existing directory, run [`fdl init`](/reference/cli#fdl-init) inside it without arguments.

## Register the CSV

Use a text editor to save these three lines as `data/places.csv`.

```csv
postal_code,town
0012345,East
0012345,West
```

Use `--table` to name the table and `--type` to set a column’s type. Reading `0012345` as a number would turn it into `12345`, so set `postal_code` to `string`.

```sh
fdl add data/places.csv --table main.places --type postal_code=string
```

`fdl add` records the CSV path, table name and column definitions in the `resources` list in [datapackage.json](/reference/project). FDL infers that `town` is a string from the values in the CSV.

## Build and check the postal codes

```sh
fdl build
fdl preview
```

[`fdl build`](/concepts/storage) reads the registered CSV and checks column names and types. On success it saves a local commit and updates `dist/`.

Open the URL printed by `fdl preview` in your browser and run this query in the SQL editor.

```sql
SELECT postal_code, town
FROM main.places
WHERE postal_code = '0012345'
ORDER BY town;
```

Both rows show the full postal code, `0012345`.

| postal_code | town |
| --- | --- |
| `0012345` | East |
| `0012345` | West |

Press Ctrl+C in the terminal to stop the preview.

## Update the CSV

After adding rows or correcting values, run `fdl build` again. Repeating `fdl add` with the same table name returns an error. If you also change column names or types, edit `schema.fields` in `datapackage.json` before building.

## Next steps

- [Generate a CSV with a script](/guides/scripts)
- [Describe the table and its columns](/guides/metadata)
- [Share the release](/guides/share)
