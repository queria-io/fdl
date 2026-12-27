---
title: Moving from FDL 0.x
description: Publish a dataset written by the Python CLI in the layout of FDL 2, on the same host and the same data files.
---

FDL 0.x, the Python CLI, keeps versions of a DuckLake metadata file under `versions/` and names the current one in `refs/heads/main`. FDL 2 publishes Iceberg metadata and a version list. This page publishes an existing dataset in the new layout. The data files stay where they are and are not copied.

Both layouts can live on the same host. Readers of `refs/heads/main` keep working, and get no new versions unless you also keep writing with the Python CLI.

## What changes

| | FDL 0.x | FDL 2 |
| --- | --- | --- |
| Readers start from | `refs/heads/main` | `datapackage.json`, the version list |
| A version is | `versions/<ID>/metadata.db`, a DuckLake catalog | `commits/<ID>.json` and Iceberg metadata under `catalog/<ID>/` |
| Readers query with | The DuckDB `ducklake` extension | Any Apache Iceberg reader. A copy of the DuckLake catalog is at `commits/<ID>.db` |
| Versions are named by | ID, branch or tag | ID, or a number such as `1.2.0` |
| You write to | A working metadata file made by `fdl clone` | A DuckLake catalog in the dataset directory, fetched with `fdl fetch` |
| Source of the dataset | None. The dataset is the host | A dataset directory with `datapackage.json`, kept in version control |

FDL 2 has no branches, tags or merges.

## 1. Make a dataset directory

```sh
export FDL_AUTHOR_NAME=Alice
mkdir towns-src && cd towns-src
fdl init --name towns
```

Use your own author name and the existing dataset name. This example uses a local dataset named `towns` with a table `main.towns` containing a code, a name and a population, in that order. It starts with one row.

## 2. Take the current catalog

Copy the frozen metadata of the version that `refs/heads/main` names into the dataset directory. For a dataset in the folder `../towns`:

```sh
cp "../towns/versions/$(cat ../towns/refs/heads/main)/metadata.db" metadata.db
```

For a dataset on S3-compatible storage, download the same two files with the tool that you use for the bucket.

## 3. Name the catalog and the host

Add both to `datapackage.json`:

```json
"fdl:ducklake": { "catalog": "metadata.db", "path": "tables/" },
"fdl:publish": {
  "local": { "url": "http://localhost:8001/", "store": "../towns" }
}
```

- `path` is where the data files are under the dataset root. FDL 0.x writes them to `tables/`
- `store` is the place of the existing dataset, and `url` is the URL that serves it

## 4. Commit, push and publish

The data files are on the host and not in the dataset directory, so name the host in the commit. FDL then reads them there to record their hashes and to make the profiles:

```sh
fdl commit --to local -m "Publish in the new layout"
fdl push
fdl publish
```

```
warning: datapackage.json/licenses: the dataset has no license
first commit: 1 table
01a2ab75-30bd-7242-bcaa-7d560bef1618
pushed 01a2ab75-30bd-7242-bcaa-7d560bef1618 to http://localhost:8001/
published 01a2ab75-30bd-7242-bcaa-7d560bef1618 as 1.0.0
```

The host now has both layouts. The files of FDL 0.x are untouched:

```
towns/
  fdl.json  HEAD  refs/  refs.json  versions/     FDL 0.x
  datapackage.json  releases/  commits/  catalog/  FDL 2
  assets/  profiles/  rest/  index.html            FDL 2
  tables/main/towns/ducklake-….parquet             read by both
```

## 5. Build the next version

Move the local copy aside. Choose an unused name for the backup. `fdl fetch` writes the latest published catalog to `metadata.db` and stops if that file already exists.

```sh
mv metadata.db ../towns-original.db
fdl fetch
```

```
fetched the DuckLake catalog of 1.0.0
```

Start DuckDB in `towns-src`. Replace `/abs/path/towns/tables/` with the absolute path of `../towns/tables/`. Insert a row and exit with `.quit` before you run the shell commands.

```sql
ATTACH 'ducklake:metadata.db' AS lake (
  DATA_PATH '/abs/path/towns/tables/', OVERRIDE_DATA_PATH true,
  DATA_INLINING_ROW_LIMIT 0
);
INSERT INTO lake.main.towns VALUES (13104, 'Shinjuku', 349385);
```

```sh
id=$(fdl commit --to local -m "Add Shinjuku")
fdl push "$id"
fdl publish "$id"
```

```
warning: datapackage.json/licenses: the dataset has no license
patch  main.towns: data changed, 1 to 2 rows
pushed 01a2ab75-7a68-75ac-997b-b50437d7fd3f to http://localhost:8001/
published 01a2ab75-7a68-75ac-997b-b50437d7fd3f as 1.0.1
```

## Descriptions and declarations

Declarations made with `fdl table`, such as primary keys, are not read from the old versions. Write them in a description file in the dataset directory:

```yaml
# docs/towns.fdl.yml
$schema: https://fdl.queria.io/schemas/table/v1.json
table: main.towns
title: Towns
primary_key: [code]
```

See [Describe the dataset](/guides/publishing#describe-the-dataset).

## While both layouts are on the host

- `fdl expire` refuses the host, because a version under `versions/` may read the same data files
- `fdl withdraw` warns that it does not check the versions under `versions/`. Withdraw those with the Python CLI
- A version written by FDL 2 does not move `refs/heads/main`. To keep readers of the old layout up to date, publish there with the Python CLI as well

## Attach the DuckLake catalog

Run `fdl serve` in `towns-src`. In a second terminal, run `fdl log` in the same directory. Replace `<towns-commit>` with the commit ID of `1.0.1` and run this SQL in DuckDB.

```sql
ATTACH 'ducklake:http://localhost:8001/commits/<towns-commit>.db' AS towns (READ_ONLY);
SELECT * FROM towns.main.towns;
```

The entry `fdl:ducklakeCatalog` of the commit manifest names the copy. It holds the latest snapshot only.

DuckDB 1.5 and later can open the copy of a catalog in version 1.0 of the DuckLake format, also when DuckDB 2.0 wrote the catalog. A catalog that DuckDB 2.0 created has version 1.1, and reading it needs DuckDB 2.0.
