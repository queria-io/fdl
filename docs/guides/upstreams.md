---
title: Upstream datasets and mirrors
description: Copy a published version to a folder and record the version used to build another dataset.
---

Use the `shop` dataset from [Getting started](/getting-started) through version `1.1.1`. Run `fdl serve` in `shop` and leave it running. Open another terminal in an empty folder. This guide uses the DuckDB 2.0 CLI.

If Git’s `user.name` is unset, set the environment variable `FDL_AUTHOR_NAME` to the name you want to publish.

## Copy a version

`fdl mirror` copies one version at a time. Copy version `1.0.0` and then the latest version to the same folder:

```sh
fdl mirror http://localhost:8000/ copy 1.0.0
fdl mirror http://localhost:8000/ copy
cat copy/datapackage.json
```

The list in `copy/datapackage.json` contains the two versions you copied. Follow each entry's `path` to its commit manifest. The paths in that manifest are relative to `copy/`. The Iceberg metadata and REST catalog stay on the original host because they contain its URLs.

- Use a dedicated empty folder or an empty prefix on [S3-compatible storage](/guides/publishing). Keep other files out of it.
- Run the command again to update the copy. FDL skips files of the expected size. It deletes files of withdrawn or expired versions unless another version in the copy still needs them.
- FDL reads up to 200 files a minute over HTTP by default. Set `--per-minute` to follow the host's rate limit.

## Pin the inputs to a build

Make a dataset of sales totals. Its input, `shop`, is called an upstream dataset. Use the original host's reader URL. FDL needs to read it without credentials and includes the URL in the commit.

```sh
mkdir totals && cd totals
fdl init
```

Add this property beside `name` in `datapackage.json`. Keep the other properties:

```json
{
  "fdl:upstreams": { "shop": "http://localhost:8000/" }
}
```

Run `fdl pin` before you build. It saves each upstream's latest version in `.fdl/upstreams.json` and prints one line per upstream:

```sh
fdl pin > pins.txt
cat pins.txt
```

The line starts with `FDL_UPSTREAM_SHOP=`. The URL after it points to the catalog of a specific commit. Use that URL for the query so a new publication during the build cannot change the input:

```sh
endpoint=$(sed -n 's/^FDL_UPSTREAM_SHOP=//p' pins.txt)
duckdb -c "
INSTALL iceberg; LOAD iceberg;
ATTACH 'x' AS shop (TYPE iceberg, URI '$endpoint',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
COPY (SELECT store, sum(amount) AS total FROM shop.main.sales
      GROUP BY store ORDER BY store) TO 'totals.csv' (HEADER);
"
cat totals.csv
fdl add totals.csv
fdl commit
```

`cat totals.csv` prints these totals:

```csv
store,total
Shibuya,2700
Ueno,1750
```

Stop `fdl serve` with Ctrl+C in the first terminal.

The commit manifest records each upstream's name, URL, dataset ID, version, commit ID and manifest hash under `fdl:upstreams`. FDL records what you pinned. It cannot check which URL your query used.

Run `fdl pin` again to pick up newer versions before the next build. A change to an upstream's version alone produces no commit. FDL records it with the next change to your data or descriptions.

To use identifiers defined by another dataset, list it under `fdl:definitions` in the same format. `fdl pin` also records those versions and prints catalog URLs only for `fdl:upstreams`. List a dataset under both keys if you use both its data and its definitions.

A dataset under `fdl:definitions` can be private if its URL is under `AWS_ENDPOINT_URL`. `fdl pin` then reads it with the [credentials for pushing](/guides/publishing). The commit manifest names that dataset and its identifiers, so readers of a public dataset can see them.
