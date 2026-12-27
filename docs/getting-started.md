---
title: Getting started
description: Publish a CSV file from an empty folder and read it with DuckDB.
---

This page makes a dataset from a CSV file, publishes it to a local folder and reads it over HTTP as a reader would. The same commands publish to S3-compatible storage: see [Publishing](/guides/publishing#hosts).

## Install

FDL 2 is a preview. Install it with [uv](https://docs.astral.sh/uv/) on Linux (glibc 2.35 or later) or macOS, x86_64 or ARM:

```sh
uv tool install --prerelease allow fdl-cli
fdl --version
```

On Windows, use FDL in [WSL](https://learn.microsoft.com/windows/wsl/install) with Ubuntu 22.04 or later, and install it with the same command.

Without uv, download the archive for your machine from a [release](https://github.com/queria-io/fdl/releases) whose tag starts with `cli-v`, unpack it and put `fdl` on your `PATH`.

This page needs `2.0.0-alpha.8` or later.

This page also uses [DuckDB](https://duckdb.org/) 1.5 or later to read the result.

## Make a dataset

Save this as `sales.csv`:

```csv
date,store,amount
2026-12-01,Shibuya,1200
2026-12-01,Ueno,800
2026-12-02,Shibuya,1500
```

Make the dataset directory beside it:

```sh
mkdir shop && cd shop
fdl init
```

```
created ./datapackage.json
```

`fdl init` writes three files. `datapackage.json` is the source of the dataset, with its name and a permanent ID. `README.md` is the guide that readers get with the data. `.gitignore` leaves out `.fdl/` and `tables/`.

## Add a table

```sh
fdl add ../sales.csv
```

```
added table main.sales
  date    date
  store   string
  amount  integer
```

FDL copies the rows to a Parquet file under `tables/` and lists the table with its columns in `datapackage.json`. The table is `main.sales`: it takes the name of the file, in the schema `main`. To choose the name, the schema or the type of a column, see [Add a table](/guides/publishing#tables).

## Name a host

A host is where the dataset is published. Start with a folder on your computer. Without an argument, it is `site` in the dataset directory:

```sh
fdl host add
```

```
added host default: files in site, read at http://localhost:8000/
```

FDL writes the host to `datapackage.json` and adds the folder to `.gitignore`. To publish on the internet, add `--url` with the address where readers will get the files: see [Hosts](/guides/publishing#hosts).

## Commit and publish

```sh
fdl commit -m "First sales"
fdl publish
```

```
warning: datapackage.json/licenses: the dataset has no license
first commit: 1 table
01a2ab74-24a2-7329-a29c-a9b8f54c74f8
pushed 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 to http://localhost:8000/
published 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 as 1.0.0
```

- `fdl commit` freezes the table and prints the ID of the commit. Yours differs
- `fdl publish` copies the commit to `site`, writes the Iceberg metadata of the table, and gives the commit the version `1.0.0` and adds it to the version list

`site` now holds everything a reader needs:

```
site/
  datapackage.json                              the version list
  releases/1.0.0.json
  commits/01a2ab74-….json                       the commit manifest
  catalog/01a2ab74-…/main.sales/metadata/
    v1.metadata.json                            Iceberg metadata
    snap-1.avro
    data.avro
  rest/                                         Iceberg REST catalog
  tables/sales/341a3399….parquet                the rows
  assets/eb881200…                              README.md
  profiles/2386f23f….json                       a summary of the table
```

## Serve the folder

Readers get the files over HTTP. `fdl serve` serves the folder on your computer, at the URL of the host:

```sh
fdl serve
```

Open http://localhost:8000/ in a browser to see the page about the dataset.

Leave it running and open another terminal for the next steps.

## Read it with DuckDB

`fdl log` lists the published versions and their commits:

```sh
fdl log
```

```
1.0.0  01a2ab74-24a2-7329-a29c-a9b8f54c74f8  2026-12-25T00:42:31Z  Alice
    First sales
```

`fdl url --sql` prints the statement that reads the latest version with DuckDB:

```sh
fdl url --sql
```

```
ATTACH 'x' AS "shop" (TYPE iceberg, ENDPOINT 'http://localhost:8000/rest', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
```

In DuckDB, load the iceberg extension and run that statement:

```sql
INSTALL iceberg; LOAD iceberg;
-- Paste the ATTACH statement here.

SELECT * FROM shop.main.sales ORDER BY date, store;
```

```
┌────────────┬─────────┬────────┐
│    date    │  store  │ amount │
│    date    │ varchar │ int64  │
├────────────┼─────────┼────────┤
│ 2026-12-01 │ Shibuya │   1200 │
│ 2026-12-01 │ Ueno    │    800 │
│ 2026-12-02 │ Shibuya │   1500 │
└────────────┴─────────┴────────┘
```

## Describe the table

Readers see columns and types, but not what they mean. Create `docs/sales.fdl.md` in the dataset directory:

```markdown
---
$schema: https://fdl.queria.io/schemas/table/v1.json
table: main.sales
title: Sales
columns:
  - name: amount
    description: Total price including tax
---
Each row represents the sales of one store on one day.
```

```sh
fdl preview
```

```
table	title	columns	described	guide
main.sales	Sales	3	1	yes
```

Commit it, and look at what publishing would change before you publish:

```sh
fdl commit -m "Describe the sales table"
fdl diff latest 01a2ab74-b108-76e0-8eb6-9311025c0484
```

```
minor  document docs/sales.fdl.md: added
minor  main.sales.amount: description changed
minor  main.sales: title changed
```

`fdl diff` takes the ID that `fdl commit` printed. `fdl commit` lists the changes since the previous commit too. Descriptions make a minor version:

```sh
fdl publish
```

```
published 01a2ab74-b108-76e0-8eb6-9311025c0484 as 1.1.0
```

## Update the data

Add a row to `sales.csv` and import the file again. `fdl add` replaces the table:

```sh
echo "2026-12-02,Ueno,950" >> ../sales.csv
fdl add ../sales.csv
fdl commit -m "Add Ueno on December 2"
fdl publish
```

```
published 01a2ab74-b478-7769-9ffd-311d87e296d5 as 1.1.1
```

Only the data changed, so this is a patch version. Version `1.0.0` is still readable at its own URL, with its three rows.

```sh
fdl diff 1.0.0 latest
```

```
minor  document docs/sales.fdl.md: added
minor  main.sales.amount: description changed
minor  main.sales: title changed
patch  main.sales: data changed, 3 to 4 rows
```

## Next steps

- The [tutorial](/tutorials/census) publishes two tables, updates them over five versions and undoes a mistake
- [Publishing](/guides/publishing) covers S3-compatible storage, datasets built with DuckLake and scheduled jobs
- [Publish on GitHub Pages](/guides/github-pages) updates a public dataset every day with GitHub Actions
- [Versions](/guides/versions) covers going back to an earlier version and deleting data
- [Reading](/guides/reading) covers pinning a version, reading the descriptions, and geometry columns
