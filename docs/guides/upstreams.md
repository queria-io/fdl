---
title: Dependencies
description: Declare upstream dataset dependencies with SemVer ranges, lock exact versions in fdl-lock.json, and run reproducible builds.
---

A dataset can depend on other published FDL datasets — just like a package declares dependencies in `package.json` and pins them in a lockfile.

Serve the published shop package through version 1.1.1 at http://localhost:8000/ with a static HTTP server. Start in a new directory.

If Git’s `user.name` is unset, set `FDL_AUTHOR_NAME` to the author name you want to publish.

## Declare and lock a dependency

Create a new dataset of sales totals and add `shop` as a dependency with a SemVer range:

```sh
mkdir totals && cd totals
fdl init
fdl install http://localhost:8000/ --name shop --version "^1.0.0"
```

A URL requires `--name`. Installing by package name, as in `fdl install owner/shop`, defaults to `shop`. Queries read table data on demand.

The example adds this declaration to `datapackage.json`.

```json
{
  "dependencies": {
    "shop": {
      "url": "http://localhost:8000/",
      "version": "^1.0.0"
    }
  }
}
```

FDL writes the declaration, resolved URL, dataset ID, version, commit ID and manifest SHA-256 to `fdl-lock.json`.

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/lock.json",
  "lockfileVersion": 2,
  "dependencies": {
    "shop": {
      "url": "http://localhost:8000/",
      "id": "…",
      "version": "1.1.1",
      "commit": "01a2ab74-…",
      "requested": {"url": "http://localhost:8000/", "version": "^1.0.0"},
      "hash": "sha256:…"
    }
  }
}
```

Commit `fdl-lock.json` to Git alongside `datapackage.json` so every CI run and collaborator builds against the exact same upstream snapshot.

Dependency names must match `[a-z_][a-z0-9_]*` and cannot end with `_version`, `_manifest`, or `_token` (reserved for environment variable suffixes).

## Build a table with SQL

Use the alias from `fdl install` as the first part of `alias.schema.table`. Save this query as `build.sql`.

```sql
CREATE OR REPLACE TABLE totals AS
SELECT store, sum(amount) AS total
FROM shop.main.sales
GROUP BY store;
```

```sh
fdl sql build.sql
echo "SELECT * FROM totals ORDER BY store" | fdl sql -
fdl check
```

`fdl sql` selects your working DuckLake catalog `lake` by default. You can read `lake.main.totals` in later sessions. Publish separately with `fdl publish`. For interactive queries, install the DuckDB CLI on PATH with the same version as FDL’s Python DuckDB and run `fdl duckdb`.

Keep related writes in the same file. For example, if you empty `totals` with `DELETE` and the following `INSERT` fails, `fdl sql` restores the original rows. Separate invocations commit independently. Omit `BEGIN` and `COMMIT` because FDL manages the transaction.

Automatic connection setup checks declarations against the lock and verifies the pinned releases and manifest hashes with their hosts each time. It verifies packages without tables and skips attaching them. Tables require public HTTP(S) access. Avoid `lake`, `memory`, `system` and `temp` as aliases for table inputs. DuckDB may download extensions on first use. Run only trusted SQL.

## Use Python or dbt

In a Python environment with `fdl-cli` installed, use the DuckDB connection returned by `fdl.connect(root=".")`.

```python
import fdl

with fdl.connect() as db:
    print(db.sql("SELECT * FROM shop.main.sales LIMIT 5").fetchall())
```

Use `fdl.attach_inputs(db, root=".")` to add only the inputs to an existing DuckDB connection. This leaves its default catalog unchanged. Choose aliases that do not clash with existing catalogs.

For dbt-duckdb, install `fdl-cli` in the same Python environment and create `fdl_inputs.py` in your project root.

```python
from dbt.adapters.duckdb.plugins import BasePlugin
import fdl


class Plugin(BasePlugin):
    def configure_connection(self, conn):
        fdl.attach_inputs(conn)
```

Use these settings in the output entry of `profiles.yml`. dbt opens the destination and the plugin adds all input catalogs on each connection.

```yaml
type: duckdb
path: ":memory:"
database: work
schema: main
extensions: [httpfs, iceberg, ducklake]
attach:
  - path: "ducklake:{{ env_var('FDL_WORKING') }}"
    alias: work
    is_ducklake: true
    options:
      data_path: "{{ env_var('FDL_DATA_PATH') }}"
      data_inlining_row_limit: 0
module_paths: ["."]
plugins:
  - module: fdl_inputs
```

Use the `SELECT` as a dbt table model and run `fdl run -- dbt build`. The launcher checks the lock locally and sets [environment variables](/reference/cli). For scripts that manage their own connections, `fdl run -- python build.py` passes the pinned catalog URL in `FDL_DEP_SHOP` and manifest URL in `FDL_DEP_SHOP_MANIFEST`.

## Update and verify locked versions

- `fdl list` shows each declared dependency, its range, and its locked version
- `fdl install` resolves only unlocked or changed declarations without upgrading already-locked versions
- `fdl install --frozen` — Verification requires an existing `fdl-lock.json`. Check all dependency declarations against the lock before contacting any host, then verify the pinned releases and manifest hashes. Verification never creates or updates the file.
- `fdl update` (or `fdl update shop`) upgrades locked versions to the newest published version matching each declared SemVer range
- `fdl uninstall shop` removes the dependency from both `datapackage.json` and `fdl-lock.json`

A change to a pinned version alone can be recorded with `fdl commit`.

## Authenticated dependencies

Private upstream hosts are authenticated with per-dependency tokens or `~/.config/fdl/credentials.toml` — see [Private hosts and authentication](/guides/authentication) and [Credentials](/spec/credentials):

- Set `FDL_DEP_<NAME>_TOKEN` (for example `FDL_DEP_SHOP_TOKEN`) in CI or shell environments. `FDL_TOKEN` is only sent to `--from` hosts and is never forwarded to dependencies
- Or configure URL-scoped tokens, custom headers, or `credential_process` in `~/.config/fdl/credentials.toml` (permissions `0600`)
- Never write tokens or secrets into `datapackage.json` or `fdl-lock.json`
