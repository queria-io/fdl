---
title: Build tables with SQL and dbt
description: Use the working DuckLake catalog or publish tables from an external catalog.
---

If you [imported a file](/creating/import), your tables are already in a local DuckLake catalog. FDL manages the files for you. Start here to build a new table in SQL, run an existing dbt project or use a catalog that another tool manages.

## Build a table in SQL

From the project with `main.sales`, run the following commands.

```sh
echo 'CREATE TABLE main.totals AS SELECT code, sum(amount) AS total FROM main.sales GROUP BY code' | fdl sql -
echo 'SELECT * FROM main.totals ORDER BY code' | fdl sql -
fdl check
```

The new table stays in the project for the next session. To include only the output, use an [installed package](/using/install) as the input in a new project. Every table in your working catalog is a candidate for publication.

## Run dbt with the working catalog

Run `fdl init` in your dbt project root and install `dbt-duckdb` and `fdl-cli` in the same Python environment. The example uses a dependency called `shop` with columns `code` and `amount` in `main.sales`.

For [private inputs](/publishing/authentication), verify the URL and set `FDL_DEP_SHOP_TOKEN` or configure `credentials.toml` for that URL. You need read access during both installation and the build. Keep credentials out of `profiles.yml` and models. Run only trusted projects.

```sh
fdl install https://data.example.org/shop/ --name shop
fdl install --frozen
```

Create `fdl_inputs.py` in your project root. The same plugin works for public and private inputs. It verifies pinned inputs when connecting and reads the ranges it needs from private tables without `fdl mirror`. Direct authentication requires a build with this feature. Versions through 0.56.1 support only public inputs.

```python
from dbt.adapters.duckdb.plugins import BasePlugin
import fdl


class Plugin(BasePlugin):
    def configure_connection(self, conn):
        fdl.attach_inputs(conn)
```

Use these settings in the output entry of `profiles.yml`. dbt opens the destination and calls the plugin for each connection.

```yaml
type: duckdb
path: ":memory:"
database: work
schema: main
extensions: [httpfs, iceberg, ducklake]
attach:
  - path: "ducklake:{{ env_var('FDL_WORKING', '') }}"
    alias: work
    is_ducklake: true
    options:
      data_path: "{{ env_var('FDL_DATA_PATH', '') }}"
      data_inlining_row_limit: 0
module_paths: ["."]
plugins:
  - module: fdl_inputs
```

Save this model as `models/totals.sql`.

```sql
{{ config(materialized='table') }}
SELECT code, sum(amount) AS total
FROM shop.main.sales
GROUP BY code
```

```sh
fdl run -- dbt build
fdl check
fdl status
```

`fdl run` validates the local lock and passes [environment variables](/reference/cli) to dbt. dbt uses `FDL_WORKING` and `FDL_DATA_PATH` to write to the same catalog as `fdl sql`. Keep staging models out of the published catalog. Generate optional [table descriptions](/creating/metadata) from `target/manifest.json` in your build. List any SQL files you want to distribute as [named resources](/creating/resources).

## Use an existing DuckLake catalog

If dbt already writes to `metadata.db` with a data directory of `tables/`, run `dbt build`, then `fdl config ducklake metadata.db --path tables/` before `fdl check`. FDL saves this setting locally. Close the writer before committing.

### Write directly to object storage

Use a separate dataset for this example. Start in another empty folder. Replace the bucket, prefix and URL with your own.

```sh
fdl init --name orders
fdl host add s3://example-bucket/samples/orders/ --url https://data.example.org/samples/orders/ --name remote
```

For an existing [DuckLake](https://ducklake.select/) dataset, select the external catalog and the data prefix relative to the host root.

```sh
fdl config ducklake metadata.db --path tables/
```

`fdl commit` reads the latest snapshot of the catalog and makes one table per DuckLake table, named `<schema>.<table>`. The data files are referenced where DuckLake wrote them, so they must already be on the host or in the dataset directory.

- Write with `DATA_INLINING_ROW_LIMIT 0`. Tables with rows or deletions inlined in the catalog are refused
- Integers wider than 64 bits and `UBIGINT` have no Iceberg type. Cast them to `BIGINT` or `DECIMAL`
- A table is refused if a column was added to it with a default value. Create the table again with the column
- Partitioned tables are written as unpartitioned Iceberg tables

Run this in DuckDB with an S3 secret for the bucket. DuckDB writes the data files to the host. Close DuckDB before committing.

```sql
ATTACH 'ducklake:metadata.db' AS lake
  (DATA_PATH 's3://example-bucket/samples/orders/tables/', DATA_INLINING_ROW_LIMIT 0);
CREATE TABLE lake.main.orders AS SELECT 1 AS id;
```

```sh
fdl publish --to remote
```

### Build on the published version

A build that only adds or replaces some rows needs the DuckLake catalog that the last build left. Each commit can keep a copy of the catalog on the host. The copy is as public as the data, including the SQL of views and macros.

In a fresh checkout or CI job, repeat the setup before fetching the catalog. For this example, copy `datapackage.json` and `README.md` to an empty folder and run these commands there.

```sh
fdl host add s3://example-bucket/samples/orders/ --url https://data.example.org/samples/orders/ --name remote
fdl config ducklake metadata.db --path tables/
fdl ducklake fetch --to remote
```

`fdl ducklake fetch` takes the latest version unless you name another. It never overwrites a catalog. If nothing is published yet, it says so and succeeds.

The data files stay on the host, and the build may write new ones straight there. DuckDB reads and writes those files with its own credentials. Set up the S3 secret again in DuckDB. Attach the fetched catalog with the URL of the host's data path and add a row.

```sql
ATTACH 'ducklake:metadata.db' AS lake
  (DATA_PATH 's3://example-bucket/samples/orders/tables/', OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0);
INSERT INTO lake.main.orders VALUES (2);
```

Close DuckDB and publish the update:

```sh
fdl publish --to remote
```

### Reuse remote files during a commit

For an initial DuckLake commit against S3, set `FDL_SCAN_TEMP_DIR` to an existing private directory with space for all data and delete files. FDL streams each object while computing SHA-256 and reuses the temporary copy for key checks and profiles. The copy is removed when the commit finishes or raises an error. A forced process termination may leave temporary files behind.

Without this setting, with mixed local or previously hashed inputs, or when there is insufficient space at the initial check, scans use the original storage. Leave additional free space for DuckDB and other processes.

### Limit memory for key checks and profiles

Set `FDL_SCAN_MEMORY_MIB=4096` to give each scan connection a DuckDB memory budget of 4096 MiB and use at most four threads. The value must be a whole number of MiB, at least 128. By default DuckDB chooses its own settings. A smaller budget may slow down checks and require temporary disk space. This controls DuckDB buffers, not the total process memory. Key checks remain exact.

## Offer a read-only DuckLake catalog

Use this when readers need DuckLake views or macros in addition to the Iceberg tables. Review **all** definitions and defaults first. Anyone with access to the database can inspect literal values and SQL. Never embed credentials or private paths. Use only trusted databases and SQL. Keep writer storage, especially `commits/`, private.

```sh
fdl publish --ducklake -m "Publish sales with SQL definitions"
```

Opt in on each release at its first upload. If you upload separately, run `fdl push --ducklake` before publishing. You cannot add a database to a previously pushed commit. A metadata-only commit keeps the previous definitions. A normal commit tracks changes to views and macros even if all rows are unchanged.

Newly published databases use DuckLake 1.0. Read them with DuckDB 1.5.2 or later. The default extension in 1.5.0 and 1.5.1 expects DuckLake 0.4. The publishing CLI still requires DuckDB 2.0.1 or later. Nested schemas cannot be exported. Views and macros must use SQL supported by the reader.

Databases already pushed with FDL 0.60.0 remain unchanged. To finish an interrupted publication in its original format, retry with the original CLI. For DuckDB 1.5 readers, upload a new commit with `--ducklake` on its first push.

Resolve the version once with `fdl url`. Replace COMMIT with that commit ID and use the same host throughout the query.

```sql
ATTACH 'ducklake:https://example.org/shop/catalog/COMMIT/metadata.db'
  AS shop (READ_ONLY);
USE shop;
SELECT * FROM main.sales;
```

A table macro can resolve unqualified names in the caller's current catalog. Use a dedicated connection per version or pass the fully qualified name to DuckDB's `query_table`. Define the macro in the working catalog before publishing.

```sql
CREATE MACRO main.rows_of(tab) AS TABLE FROM query_table(tab);
```

With two releases attached as `older` and `newer`, select the intended table explicitly.

```sql
SELECT count(*) FROM older.main.rows_of('older.main.sales');
SELECT count(*) FROM newer.main.rows_of('newer.main.sales');
```

Both readers share data Parquet files. DuckLake also needs its delete files. A deletion hides rows in queries but does not erase the underlying bytes. Do not grant raw file access where row-level restrictions are required.
