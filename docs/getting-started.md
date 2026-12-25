---
title: Getting started
description: Publish a CSV file from an empty folder and read it with DuckDB.
---

This page makes a dataset from a CSV file, publishes it to a local folder and reads it over HTTP as a reader would. The same commands publish to S3-compatible storage: see [Publishing](/guides/publishing#hosts).

## Install

FDL 2 is a preview. Each [release](https://github.com/queria-io/fdl/releases) whose tag starts with `cli-v` has a binary for Linux (x86_64, glibc 2.35 or later) and macOS (Apple silicon). Download the archive for your machine, unpack it and put `fdl` on your `PATH`:

```sh
tar -xzf fdl-aarch64-apple-darwin.tar.gz
./fdl --version
```

This page needs `2.0.0-alpha.4` or later. If no release has that version, build it from source: clone the repository, check out the `v2` branch and run `cargo build --release -p fdl`. The binary is `target/release/fdl`.

This page also uses [DuckDB](https://duckdb.org/) 1.5 or later to read the result, and Node.js to serve the folder.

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
added table sales
```

FDL copies the rows to a Parquet file under `tables/` and lists the table with its columns in `datapackage.json`. The table is `main.sales`.

## Name a host

A host is where the dataset is published. Add one to `datapackage.json`, beside `name`:

```json
"fdl:publish": {
  "local": { "url": "http://localhost:8000/", "store": "../site" }
}
```

`store` is where FDL writes the files. `url` is where readers will get them.

## Commit, push and publish

```sh
fdl commit -m "First sales"
fdl push
fdl publish
```

```
01a2ab74-24a2-7329-a29c-a9b8f54c74f8
pushed 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 to http://localhost:8000/
published 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 as 1.0.0
```

- `fdl commit` freezes the table and prints the ID of the commit. Yours differs
- `fdl push` copies the commit to `../site` and writes the Iceberg metadata of the table
- `fdl publish` gives the commit the version `1.0.0` and adds it to the version list

`../site` now holds everything a reader needs:

```
site/
  datapackage.json                              the version list
  releases/1.0.0.json
  commits/01a2ab74-….json                       the commit manifest
  catalog/01a2ab74-…/main.sales/metadata/
    v1.metadata.json                            Iceberg metadata
    snap-1.avro
    data.avro
  tables/sales/01a2ab73-….parquet               the rows
  assets/eb881200…                              README.md
  profiles/2386f23f….json                       a summary of the table
```

## Serve the folder

Readers get the files over HTTP, with Range requests. Serve the folder at the URL that you named:

```sh
npx http-server ../site -p 8000 --cors
```

Leave it running and open another terminal for the next steps.

## Read it with DuckDB

The version list names the versions and their commits:

```sql
SELECT r."fdl:version" AS version, r."fdl:commit" AS commit
FROM (SELECT unnest(resources) AS r FROM read_json('http://localhost:8000/datapackage.json'));
```

```
┌─────────┬──────────────────────────────────────┐
│ version │                commit                │
│ varchar │                 uuid                 │
├─────────┼──────────────────────────────────────┤
│ 1.0.0   │ 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 │
└─────────┴──────────────────────────────────────┘
```

Read the table with the iceberg extension. Put your commit ID into the URL:

```sql
INSTALL iceberg; LOAD iceberg;

SELECT * FROM iceberg_scan('http://localhost:8000/catalog/01a2ab74-24a2-7329-a29c-a9b8f54c74f8/main.sales/metadata/v1.metadata.json')
ORDER BY date, store;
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

`fdl diff` takes the ID that `fdl commit` printed. Descriptions make a minor version:

```sh
fdl push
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
fdl push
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

- [Publishing](/guides/publishing) covers S3-compatible storage, datasets built with DuckLake and scheduled jobs
- [Versions](/guides/versions) covers going back to an earlier version and deleting data
- [Reading](/guides/reading) covers the catalog that a host on S3-compatible storage serves, which lets DuckDB attach the latest version by one URL
