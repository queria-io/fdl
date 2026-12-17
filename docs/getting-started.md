---
title: Getting started
---

Build a table of towns and look up a postal code. You need Python, pip and a POSIX shell. After installation, the exercise runs offline.

## Create a project

```sh
pip install fdl-cli
fdl init places
cd places
```

Open `datapackage.json`. The package is named `places` and starts at version `1.0.0`. Run the remaining commands here.

## Add a table

```sh
mkdir -p data
cat > data/places.csv <<'CSV'
postal_code,town
0012345,East
0012345,West
CSV
fdl add data/places.csv --table main.places --type postal_code=string
```

Two towns share a code. Specifying `string` keeps the leading zeros. Check the inferred type of `town` in [datapackage.json](/reference/project) under `resources[0].schema.fields` before building.

## Build and check the result

```sh
fdl build
fdl sql "SELECT town FROM main.places WHERE postal_code = '0012345' ORDER BY town"
```

You should see two rows, `East` then `West`. Run `fdl preview` to inspect the same table in a browser. Stop the preview with Ctrl+C.

```text
dist/
  datapackage.json
  tables/main/places/
    metadata/
    data/
```

Edit the root `datapackage.json` to change the CSV input. The generated `dist/datapackage.json` points to an Iceberg metadata file. Iceberg identifies the Parquet files and applicable deletes for that table. Change a town in the CSV and repeat the query. You still see the last successful build. Restore the example CSV before continuing, or run `fdl build` to use your edit.

[Share this version](/guides/share) or [check the project settings](/reference/project).

[Add descriptions to your columns](/guides/metadata) before sharing the package.
