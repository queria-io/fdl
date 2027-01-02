---
title: Import CSV, Parquet and JSON
description: Turn a file into a table, check inferred types and replace data safely.
---

Use `fdl add` to turn a local file into a table. For data already published as a package, [install a dependency](/using/install). For a file that readers should download unchanged, [give it a resource name](/creating/resources).

## Import a sales table

Start in an empty directory with the [CLI installed](/introduction/quick-start). In a POSIX shell, run these commands. The example keeps leading zeros in store codes and stores prices with two decimal places.

```sh
fdl init --name shop
printf 'code,amount\n01100,12.50\n13101,9.25\n' > sales.csv
fdl add sales.csv --type code=string --type 'amount=decimal(12,2)'
echo "SELECT * FROM main.sales ORDER BY code" | fdl sql -
```

The first row should show `01100` and `12.50`. FDL reads all rows when inferring CSV and JSON types, which can take time on large files. Specify types for identifiers and money before importing. Parquet already carries column types.

## Import Parquet or JSON

Try copying the two rows into a second table through Parquet. If you already have a Parquet file, skip the first command and use your own file in the second.

```sh
echo "COPY main.sales TO 'backup.parquet' (FORMAT PARQUET)" | fdl sql -
fdl add backup.parquet --name archive.sales
fdl check
```

Both tables are now part of the package. To keep only the original, run `fdl remove archive.sales`. For a JSON file such as `orders.json`, use `fdl add orders.json`. [Describe your columns](/creating/metadata) or [publish the tables](/publishing/hosts) when ready.

## Choose names and types

`fdl add FILE` imports a CSV, JSON or Parquet file as a table, and prints its name and columns. You can import the file without specifying names or types. By default, the table takes the name of the file, in the schema `main`, and FDL finds the types from the values. To decide yourself, name the table and the types:

```sh
fdl add orders.csv --name shop.orders --type store=string --type amount=number
```

- `--name` takes `TABLE` or `SCHEMA.TABLE`. For example, `shop.sales` puts the table in the `shop` schema. Choose it before you publish: to readers, another name is another table
- `--type` takes `string`, `integer`, `number`, `boolean`, `date`, `datetime`, `time` or a type of DuckDB, such as `decimal(10,2)`
- A column of a CSV file with numbers that start with 0, such as `01100`, is text. A column that is text stays text when you import the table again

For text that is not UTF-8, pass its encoding, such as `--encoding shift_jis`.

Schema and table names must match `[a-z_][a-z0-9_]*`. Columns keep their source names, including uppercase and Japanese characters.

## Replace or remove a table

```sh
fdl add sales.csv --replace --type code=string --type 'amount=decimal(12,2)'
```

If a table already exists, the import fails. Use `--replace` to replace all rows. FDL reports the old and new row counts, added and dropped columns, and type changes. Columns with unchanged names retain their IDs. Incompatible type changes roll back the import. Rename columns explicitly with DuckLake `ALTER TABLE` to keep their IDs. Changing a header in a file drops one column and adds another. Avoid independent DuckLake file cleanup because earlier commits may still reference those files.

`fdl remove TABLE` takes a table out of the next commit. Its Parquet file stays in `tables/`, and the versions already published keep the table.

## Resume work in another checkout

On first import FDL loads the DuckLake extension, creates a working catalog in `.fdl/metadata.db` and stores data under `tables/`. Import leaves the source `datapackage.json` unchanged. Keep both directories while you have unpublished changes. In a fresh checkout, configure the host with `fdl host add` and run `fdl ducklake fetch` before importing to download the latest editable catalog and its files. Projects configured with an external catalog use that catalog.
