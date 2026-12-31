---
title: Reading
description: Read a published dataset over HTTP with DuckDB, JavaScript, Data Package tools, or authenticated hosts.
---

A published dataset is read over HTTP. This page uses `<url>` for the reader URL of the host, such as `https://data.example.org/shop`. Replace it with the dataset URL without a trailing slash. For `shop` from [Getting started](/getting-started), run `fdl serve` in `shop` and use `http://localhost:8000` for `<url>` in a second terminal.

## Attach the dataset in DuckDB

`fdl url --sql` prints the statement that attaches a dataset to DuckDB. List the versions, then print the SQL for the latest version and for version `1.1.0`. For another dataset, choose a version from the list and use its schema and table names in the queries.

```sh
fdl log --from <url>
fdl url --sql --from <url>
fdl url --sql --from <url> 1.1.0
```

The statements connect to the host’s Iceberg REST catalog. You can also write them directly in DuckDB without `fdl`. Use `/rest` for the latest version and `/rest/<commit>` for a specific version. Replace `<commit>` with the commit ID from `fdl log` or the [version list](#find-the-versions).

Start DuckDB. Attach the two catalogs under separate names in the same session. For `shop` at `1.1.1` with `1.1.0` pinned, the first query returns four rows and the second returns three.

```sql
INSTALL iceberg; LOAD iceberg;

ATTACH 'shop' AS shop (TYPE iceberg, ENDPOINT '<url>/rest',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
ATTACH 'shop_pinned' AS shop_pinned (TYPE iceberg, ENDPOINT '<url>/rest/<commit>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');

SELECT * FROM shop.main.sales;
SELECT * FROM shop_pinned.main.sales;
```

- `/rest` names the latest version at the time of `ATTACH`. Readers may cache that answer for 60 seconds. Attach again to pick up a new version
- DuckDB versions before 2.0 need `DEFAULT_SCHEMA 'main'` to find the tables in `main`. `fdl url --sql` adds it if the version has a table in `main`. Leave it out for a dataset without that schema, because DuckDB 2.0 refuses to attach if the default schema does not exist

## Read offline

To query one release repeatedly, use an empty directory on the first run. If you already have a copy from another tool, choose a new folder and switch readers after checking the result.

```sh
fdl mirror https://data.example.org/shop shop-copy --version 1.1.0
```

Use a published version, a listed commit ID, or omit `--version` for the latest active release. The command prints JSON such as `{"commit":"<commit>","files":6}`. Install the Iceberg extension before going offline. Replace `<commit>` with that ID.

```sql
LOAD iceberg;
SELECT * FROM iceberg_scan('shop-copy/.fdl-mirror/<commit>/main.sales/metadata/v1.metadata.json');
```

The local Iceberg metadata uses absolute paths. Keep the folder in place, or run the command again for that commit after moving it. Keep `.fdl-mirror/` private. The copied REST responses still refer to the original host.

FDL accepts HTTP(S) or file URLs. Use the final URL because redirects fail. Private hosts use [reader credentials](/spec/credentials). HTTP requests start at least 250 ms apart by default. Adjust `--interval-ms` to the host's limit.

Repeat the command in the same folder to resume after a failure or to select another release. FDL reuses complete files with matching sizes and SHA-256 hashes. It restarts an incomplete file. Only after all downloads and local table creation succeed does `datapackage.json` switch to the selected release. Prior files remain on disk, even when the host expires a release. Keep the folder private and remove it when access ends.

## Read without DuckDB

Tables are read through the Iceberg REST catalog of the host, `<url>/rest` for the latest version or `<url>/rest/<commit>` for a specific one. It consists of static files, so any Iceberg reader that supports format version 3 can use it with HTTP GET and Range requests. The reader applies deleted rows, renamed columns and type changes, and skips files that cannot match a condition. It does not need `datapackage.json`.

### JavaScript / browser (Icebird)

In browsers, Cloudflare Workers, or Node.js, use an Iceberg library such as [Icebird](https://github.com/hyparam/icebird):

```js
import { collect, icebergQuery, restCatalogConnect } from "icebird";

const catalog = await restCatalogConnect({ url: "http://localhost:8000/rest" });
const rows = await collect(
  await icebergQuery({ catalog, query: 'SELECT * FROM "main.sales" LIMIT 10' }),
);
console.log(rows);
```

Icebird returns decimals as JavaScript numbers, which hold about 15 digits.

### Data Package tools

The manifest `<url>/datapackage-<commit>.json` describes the version: titles, descriptions, licenses, columns, relations, dependencies and documents. It is a standard Data Package 2.0. When the Parquet files of a table can be read as they are, without deleted rows or changed columns, the table also has `path`, so [Frictionless](https://framework.frictionlessdata.io/) and similar tools can open it:

```python
import urllib.request, json, polars as pl

base = "http://localhost:8000/"
catalog = json.loads(urllib.request.urlopen(base + "datapackage.json").read())
latest = [r for r in catalog["resources"] if "fdl:expired" not in r and "fdl:withdrawn" not in r][-1]
manifest = json.loads(urllib.request.urlopen(base + latest["path"]).read())

sales = next(r for r in manifest["resources"] if r["name"] == "main.sales")
paths = [sales["path"]] if isinstance(sales["path"], str) else sales["path"]
urls = [base + p for p in paths]
df = pl.read_parquet(urls)
print(df)
```

A table without `path` can only be read through Iceberg. Do not read `fdl:files`: it is a record that `fdl` keeps for its own commands, and a later release may leave it out.

FDL focuses on publishing and versioning analytical tables (Parquet + Iceberg v3 + Data Package 2.0). If you need sub-millisecond point lookups, full-text search, or spatial/vector index files alongside static hosting, pair FDL with a dedicated static index builder such as [static-db-builder](https://github.com/udus122/static-db-builder).

## Read from authenticated hosts

For private hosts requiring HTTP Bearer tokens or custom headers (see [Private hosts and authentication](/guides/authentication) and [Credentials](/spec/credentials)):

- Pass `FDL_TOKEN=<token>` with `--from <url>` on `fdl log`, `fdl url`, `fdl diff`, and `fdl export`
- Or store host-scoped credentials in `~/.config/fdl/credentials.toml` (permissions `0600`)

When `fdl url --sql --from <url>` runs against an authenticated host, it also prints a DuckDB `CREATE SECRET` statement that covers the catalog, metadata, and data files of that host. The statement has a placeholder (`<FDL_TOKEN>`, or `<header name>` for custom headers) instead of the raw secret. Replace the placeholder in your DuckDB session. DuckDB forwards custom headers when a host redirects to another host, so use them only with hosts that serve the files themselves.

## Find the versions

`fdl log --from <url>` lists the versions with their commit IDs. They are also in `<url>/datapackage.json`, as `fdl:version`, `fdl:commit`, and `path`:

```sql
SELECT r."fdl:version" AS version, r."fdl:commit" AS commit, r.path
FROM (SELECT unnest(resources) AS r FROM read_json('<url>/datapackage.json'));
```

The latest active version is the one with the highest number that has neither `fdl:expired` nor `fdl:withdrawn`.

## Read one table without the catalog

Every table of a commit has Iceberg v3 metadata at a fixed path, `catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json`:

```sql
SELECT * FROM iceberg_scan('<url>/catalog/<commit>/main.sales/metadata/v1.metadata.json');
```

## Read the descriptions

Follow the entry's `path` (`datapackage-<commit>.json` on current hosts) to read titles, descriptions, keywords, and `fdl:translations`:

```sql
SELECT r.name, r.title
FROM (SELECT unnest(resources) AS r FROM read_json('<url>/datapackage-<commit>.json'))
WHERE r.type = 'table';
```

Or run `fdl export --from <url>` to retrieve the normalized Data Package 2.0 manifest directly.

`fdl push` also writes the title and description of each table and column to the Iceberg metadata, as the `comment` of the table and the `doc` of the column (in the dataset's default language).

## Profiles

A profile lets you preview a table without downloading its Parquet files. The table's `fdl:profile` in the commit manifest gives the path from the host root, the size in bytes, and the SHA-256 hash. Table names are always qualified (`<schema>.<table>`, such as `main.sales`):

```sql
SET VARIABLE profile_path = (
    SELECT r."fdl:profile".path
    FROM (SELECT unnest(resources) AS r
          FROM read_json('<url>/datapackage-<commit>.json'))
    WHERE r.name = 'main.sales'
);
SELECT "rows", head
FROM read_json('<url>/' || getvariable('profile_path'));
```

| Key | Contents |
| --- | --- |
| `rows` | Number of rows |
| `head` | Up to 10 rows, omitting geometry, JSON, binary, and nested columns |
| `columns` | Column names, types, and statistics such as null counts and numeric ranges |
| `geometry` | For the first geometry column, the bounding box, geometry types, and a GeoJSON sample from up to 500 rows, when available |

For numbers, text, dates, and times, `values` lists each distinct value and its count. Above 2,000 distinct values it lists only the 10 most common. In that case, `distinct_count` is an estimate for tables with more than a million rows.

`fdl commit` reuses the profile when the files and columns stay the same. It skips hidden tables and warns if it cannot generate a profile. Check for `fdl:profile` before using it in a reader.

## Geometry columns

Geometry columns are published as Iceberg v3 geometry. With the DuckDB `iceberg` and `spatial` extensions loaded, a query can use functions such as `ST_Area(shape)` directly on a geometry column named `shape`. See [Geometry and asset columns](/guides/geometry-and-assets) for an example.

## Attach the DuckLake catalog

For a dataset built with DuckLake, check the commit manifest for `fdl:ducklakeCatalog`. It names the copy of the catalog for that commit (`commits/<commit>.db`), holding only the latest snapshot.

```sql
ATTACH 'ducklake:<url>/commits/<commit>.db' AS lake (READ_ONLY);
```

DuckDB 1.5 and later can open the copy of a catalog in version 1.0 of the DuckLake format, also when DuckDB 2.0 wrote the catalog. A catalog that DuckDB 2.0 created has version 1.1, and reading it needs DuckDB 2.0.
