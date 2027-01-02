---
title: Getting started
description: Publish a CSV file from an empty folder and read it with DuckDB.
---

This page makes a dataset from a CSV file, publishes it to a local folder and reads it over HTTP as a reader would. The same commands publish to S3-compatible storage: see [Publishing](/guides/publishing#hosts).

## Install

Install FDL with [uv](https://docs.astral.sh/uv/) on Linux, macOS or Windows. uv also gets Python 3.11 or later when the machine has none.

Set `FDL_REF` to the full commit SHA of the development version you want to install from `queria-io/fdl`.

```sh
uv tool install "git+https://github.com/queria-io/fdl.git@${FDL_REF:?set FDL_REF}"
fdl --version
```

Without uv, use `pipx install "git+https://github.com/queria-io/fdl.git@${FDL_REF:?set FDL_REF}"`. Keep FDL in an environment of its own, so that its dependencies do not change those of your project.

Pin `fdl-cli==0.50.2` if you use the commands of FDL 0.50.x. Installing with unrestricted prereleases can select an older preview numbered `2.0.0rc1`. The CLI version is independent of the `schemas/v2/` URLs in dataset metadata.

This page also uses [DuckDB CLI](https://duckdb.org/) 1.5 or later to read the result.

## Make a dataset

Start in an empty folder. Save this as `sales.csv` with a newline after the last row.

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

FDL imports the rows into DuckLake under `tables/` and leaves `datapackage.json` unchanged. The table is `main.sales`: it takes the name of the file, in the schema `main`. To choose the name, the schema or the type of a column, see [Add a table](/guides/publishing#tables).

DuckDB infers CSV and JSON types from all rows. This includes mixed values and JSON fields that appear late in the file and takes longer for large inputs. Parquet supplies its own types.

If an integer candidate in a CSV contains a value like `00123`, FDL reads the column as text to preserve leading zeros. Other numeric codes can become integers, and fractional amounts can become floating-point numbers. Set types at import time to preserve codes and exact amounts.

```sh
fdl add ../payments.csv --type code=string --type 'amount=DECIMAL(38,2)'
```

## Name a host

A host is where the dataset is published. Start with a folder on your computer. Without an argument, it is `site` in the dataset directory:

```sh
fdl host add
```

```
added host default: files in site, read at http://localhost:8000/
```

FDL writes the host to `.fdl/config.json` and adds the folder to `.gitignore`. To publish on the internet, add `--url` with the address where readers will get the files: see [Hosts](/guides/publishing#hosts).

## Publish

Publishing needs an author. FDL reads `FDL_AUTHOR_NAME` first, then Git’s `user.name`. Use Alice for this example.

```sh
export FDL_AUTHOR_NAME=Alice
fdl publish -m "First sales"
```

```
warning: datapackage.json/licenses: the dataset has no license
first commit: 1 table
pushed 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 to http://localhost:8000/
published 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 as 1.0.0
```

`fdl publish` freezes the table into an immutable commit, copies it to `site`, writes the Iceberg v3 metadata of the table, gives the commit the version `1.0.0`, and adds it to the version list. Your commit ID differs.

`site` now holds everything a reader needs:

```
site/
  datapackage.json                              the version list
  datapackage-01a2ab74-….json                   the commit manifest
  releases/1.0.0.json
  catalog/01a2ab74-…/main.sales/metadata/
    v1.metadata.json                            Iceberg v3 metadata
    snap-1.avro
    data.avro
  rest/                                         Iceberg REST catalog
  tables/main/sales/341a3399….parquet           the rows
  assets/eb881200…                              README.md
  commits/01a2ab74-…/recovery.json             writer recovery record
```

## Serve the folder

In a second terminal, open the same project directory and serve only `site` with an HTTP server supporting byte ranges. This example uses Caddy.

```sh
caddy file-server --root site --listen 127.0.0.1:8000
```

Run the remaining commands in the original terminal, in `shop`.

## Read it with DuckDB

`fdl log` lists the published versions and their commits:

```sh
fdl log
```

```
1.0.0  01a2ab74-24a2-7329-a29c-a9b8f54c74f8  2026-12-25T00:42:31Z
```

Resolve the latest release to a fixed manifest and catalog.

```sh
fdl url
```

```json
{
  "version": "1.0.0",
  "commit": "01a2ab74-24a2-7329-a29c-a9b8f54c74f8",
  "manifest": "http://localhost:8000/datapackage-01a2ab74-24a2-7329-a29c-a9b8f54c74f8.json",
  "catalog": "http://localhost:8000/rest/01a2ab74-24a2-7329-a29c-a9b8f54c74f8"
}
```

Start DuckDB and replace the endpoint below with the `catalog` from your own output.

```sql
INSTALL iceberg; LOAD iceberg;
ATTACH 'x' AS "shop" (TYPE iceberg, ENDPOINT 'http://localhost:8000/rest/01a2ab74-24a2-7329-a29c-a9b8f54c74f8', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');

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

A table description tells readers what the columns mean. Exit DuckDB with `.quit`. Make a `docs` directory and save this as `docs/sales.fdl.md` in the dataset directory:

```markdown
---
$schema: https://fdl.queria.io/schemas/v2/table.json
table: main.sales
title: Sales
columns:
  - name: amount
    description: Total price including tax
---
Each row represents the sales of one store on one day.
```

```sh
fdl check
```

```
warning: datapackage.json/licenses: the dataset has no license
document README.md
document docs/sales.fdl.md
table	title	columns	described	guide
main.sales	Sales	3	1	yes
descriptions checked
```

Check what publishing would change before you publish. Save the commit ID in `id`. Both commands print the same changes. The output of `fdl diff` is shown below.

```sh
id=$(fdl commit -m "Describe the sales table")
fdl diff latest "$id"
```

```
minor  document docs/sales.fdl.md: added
patch  main.sales.amount: description changed
patch  main.sales: title changed
```

`fdl diff` takes the ID that `fdl commit` printed. `fdl commit` lists the changes since the previous commit too. Adding the document makes this a minor release. Editing just the title and description would be a patch.

```sh
fdl publish
```

```
pushed 01a2ab74-b108-76e0-8eb6-9311025c0484 to http://localhost:8000/
published 01a2ab74-b108-76e0-8eb6-9311025c0484 as 1.1.0
```

## Update the data

Add a row to `sales.csv` and import the file again. Use `--replace` to replace the table.

```sh
echo "2026-12-02,Ueno,950" >> ../sales.csv
fdl add ../sales.csv --replace
fdl publish -m "Add Ueno on December 2"
```

```
replaced table main.sales
  date    date
  store   string
  amount  integer
  rows: 3 -> 4
warning: datapackage.json/licenses: the dataset has no license
patch  main.sales: data changed, 3 to 4 rows
pushed 01a2ab74-b478-7769-9ffd-311d87e296d5 to http://localhost:8000/
published 01a2ab74-b478-7769-9ffd-311d87e296d5 as 1.1.1
```

Only the data changed, so this is a patch version. Version `1.0.0` is still readable at its own URL, with its three rows.

```sh
fdl diff 1.0.0 latest
```

```
minor  document docs/sales.fdl.md: added
patch  main.sales.amount: description changed
patch  main.sales: title changed
patch  main.sales: data changed, 3 to 4 rows
```

## Next steps

- The [tutorial](/tutorials/census) publishes two tables, updates them over five versions and undoes a mistake
- [Publishing](/guides/publishing) covers S3-compatible storage, datasets built with DuckLake and scheduled jobs
- [Publish on GitHub Pages](/guides/github-pages) updates a public dataset every day with GitHub Actions
- [Versions](/guides/versions) covers going back to an earlier version and deleting data
- [Reading](/guides/reading) covers pinning a version, reading the descriptions, and geometry columns


## Build a report in another project

Keep the HTTP server running. In another empty directory, pin the release. Queries fetch table data on demand.

```sh
fdl init --name report
fdl install http://localhost:8000/ --name inventory
fdl install --frozen
```

Save this as `build.sql`. DuckDB can return a 128-bit integer for an integer sum. Cast it to DECIMAL to store the result in Iceberg.

```sql
CREATE TABLE totals AS
SELECT sum(amount)::DECIMAL(38,0) AS total FROM inventory.main.sales;
SELECT * FROM totals;
```

```sh
fdl sql build.sql
fdl check
```

Stop Caddy with Ctrl+C before using port 8000 for another dataset.
