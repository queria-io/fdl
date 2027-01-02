---
title: Query with SQL
description: Query a locked table, save a result, compare releases or work offline.
---

Open the [project with the calendar dependency](/using/install) and run this query.

```sh
echo 'SELECT count(*) AS n FROM calendar.calendar.day' | fdl sql -
```

The count is 26,663. The dash reads SQL from standard input. Reference each input as `alias.schema.table`. Run `DESCRIBE calendar.calendar.day` the same way to inspect columns.

## Save a result as a table

Save this as `build.sql` in the project root.

```sql
CREATE OR REPLACE TABLE totals AS
SELECT count(*) AS days_in_calendar
FROM calendar.calendar.day;
```

```sh
fdl sql build.sql
echo 'SELECT * FROM totals' | fdl sql -
fdl check
```

`fdl sql` selects your working DuckLake catalog `lake` by default. You can read `lake.main.totals` in later sessions. Publish separately with `fdl publish`. For interactive queries, install the DuckDB CLI on PATH with the same version as FDL’s Python DuckDB and run `fdl duckdb`.

Keep related writes in the same file. For example, if you empty `totals` with `DELETE` and the following `INSERT` fails, `fdl sql` restores the original rows. Separate invocations commit independently. Omit `BEGIN` and `COMMIT` because FDL manages the transaction.

Automatic connection setup checks declarations against the lock and verifies the pinned releases and manifest hashes with their hosts each time. It verifies packages without tables and skips attaching them. Tables require public HTTP(S) access. Avoid `lake`, `memory`, `system` and `temp` as aliases for table inputs. DuckDB may download extensions on first use. Run only trusted SQL.

## Compare releases in a standalone DuckDB session

For manual access, replace `<url>` with the package URL without a trailing slash. These examples assume a package with a `main.sales` table published at 1.1.0 and a later version.

List the releases, then resolve the latest release and version `1.1.0`.

```sh
fdl log --from "<url>"
fdl url --from "<url>"
fdl url --from "<url>" 1.1.0
```

Each `fdl url` result is JSON with `version`, `commit`, and the verified descriptor URL `manifest`. For packages with tables it also includes `catalog`. Use the two `catalog` values as `<latest-catalog>` and `<older-catalog>` below. Both URLs stay pinned even if another version is published.

Start DuckDB. Attach the two catalogs under separate names in the same session. For `shop` at `1.1.1` with `1.1.0` pinned, the first query returns four rows and the second returns three.

```sql
INSTALL iceberg; LOAD iceberg;

ATTACH 'shop' AS shop (TYPE iceberg, URI '<latest-catalog>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none');
ATTACH 'shop_pinned' AS shop_pinned (TYPE iceberg, URI '<older-catalog>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none');

SELECT * FROM shop.main.sales;
SELECT * FROM shop_pinned.main.sales;
```

- To read a new version, run `fdl url` again and attach the returned catalog.
- Older DuckDB versions need `DEFAULT_SCHEMA 'main'` for tables in `main`. Omit it if the schema does not exist.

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

## Data Package tools

Read descriptive properties from the FDL manifest. A table has no `path` or `data`, so use Iceberg to read its rows.

FDL focuses on publishing and versioning analytical tables (Parquet + Iceberg v3 + FDL). If you need sub-millisecond point lookups, full-text search, or spatial/vector index files alongside static hosting, pair FDL with a dedicated static index builder such as [static-db-builder](https://github.com/udus122/static-db-builder).

## Read from authenticated hosts

For private hosts requiring HTTP Bearer tokens or custom headers (see [Private hosts and authentication](/publishing/authentication) and [Credentials](/spec/credentials)):

- Pass `FDL_TOKEN=<token>` with `--from <url>` on `fdl log`, `fdl url`, `fdl diff`, and `fdl export`
- Or store host-scoped credentials in `~/.config/fdl/credentials.toml` (permissions `0600`)

Configure credentials separately in DuckDB. Scope them to the dataset URL. Only use custom headers when the host serves the files without cross-host redirects.

## Find the versions

`fdl log --from "<url>"` lists the versions with their commit IDs. They are also in `<url>/datapackage.json`, as `name`, `fdl:commit`, and `path`:

```sql
SELECT r.name AS version, r."fdl:commit" AS commit, r.path
FROM (SELECT unnest(resources) AS r FROM read_json('<url>/datapackage.json'));
```

Choose the largest SemVer excluding both `fdl:expired` and `fdl:withdrawn` entries.

## Read one table without the catalog

Every table of a commit has Iceberg v3 metadata at a fixed path, `catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json`:

```sql
SELECT * FROM iceberg_scan('<url>/catalog/<commit>/main.sales/metadata/v1.metadata.json');
```

## Read the descriptions

Substitute the `manifest` value from `fdl url` for `<manifest-url>` below.

Follow the entry's `path` (`datapackage-<commit>.json` on current hosts) to read titles, descriptions, keywords, and `fdl:translations`:

```sql
SELECT r.name, r.title
FROM (SELECT unnest(resources) AS r FROM read_json('<manifest-url>'))
WHERE r.type = 'table';
```

Or run `fdl export --from <url>` to retrieve the normalized FDL manifest directly.

`fdl push` also writes the title and description of each table and column to the Iceberg metadata, as the `comment` of the table and the `doc` of the column (in the dataset's default language).

## Profiles

A profile lets you preview a table without downloading its Parquet files. The table's `fdl:profile` in the commit manifest gives the path from the host root, the size in bytes, and the SHA-256 hash. Table names are always qualified (`<schema>.<table>`, such as `main.sales`):

```sql
SET VARIABLE profile_path = (
    SELECT r."fdl:profile".path
    FROM (SELECT unnest(resources) AS r
          FROM read_json('<manifest-url>'))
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

Profiles are optional. Use `fdl commit --profile` or `fdl publish --profile -m "Update"` when creating a new commit to include column statistics and sample rows. Check the samples before publication. You cannot add profiles to a frozen commit.

## Geometry columns

Geometry columns are published as Iceberg v3 geometry. With the DuckDB `iceberg` and `spatial` extensions loaded, a query can use functions such as `ST_Area(shape)` directly on a geometry column named `shape`. See [Geometry and asset columns](/creating/resources) for an example.

## Attach the DuckLake catalog

Use the pinned Iceberg REST catalog to query tables. To resume editing, run `fdl ducklake fetch` against a trusted, configured host. The public manifest hash does not cover writer recovery records. FDL verifies the catalog against the SHA-256 in `commits/<commit>/recovery.json` and sets the data path for this checkout.

```sql
ATTACH 'ducklake:.fdl/metadata.db' AS lake (READ_ONLY);
```

This example uses the managed catalog. For an external DuckLake input, use its configured file.
