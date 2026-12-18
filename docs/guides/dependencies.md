---
title: Install and update dependencies
description: Pin a release, query its tables by name and apply a correction.
---

## Update all dependencies or just one

Keep version `1.0.0` for a monthly report and use the publisher’s default for daily analysis. Try this example in an empty directory.

```sh
fdl install example/coffee_shop@1.0.0 --as monthly
fdl install example/coffee_shop --as daily
fdl install example/coffee_costs
```

| Command | Datasets updated |
| --- | --- |
| `fdl update` | `daily` and `coffee_costs` |
| `fdl update daily` | Only `daily` |
| `fdl update monthly` | None. `monthly` stays pinned to `1.0.0`. |

If the default for `coffee_shop` changes to `1.0.1`, running `fdl update daily` moves only `daily` to `1.0.1`. To pin the report to the corrected release as well, specify the version.

```sh
fdl update monthly --from example/coffee_shop@1.0.1
```

## Update a local dependency

Dependencies installed from URLs or local paths are also pinned. This separate example applies a postal code correction.

If someone sent you a release directory, put it at `releases/places/versions/1.0.0/` under your current directory. Skip the first `cd ..` below. For a different dataset, substitute its descriptor path and table names.

Start in `places/` after [saving release 1.0.0](/guides/share). Create a project called `report` alongside `places` and `releases`.

### Query an installed table

```sh
cd ..
fdl init report
cd report
fdl install ../releases/places/versions/1.0.0/datapackage.json --as geo
fdl preview
```

Open the printed URL and run this query in the SQL editor. Stop the preview with Ctrl+C in the terminal when you finish.

```sql
SELECT town FROM geo.main.places WHERE postal_code = '0012345' ORDER BY town;
```

The query returns `East` and `West`. The alias `geo` belongs to this project. The release supplies the schema `main` and table `places`. You can query them immediately, even when `report` has no tables of its own.

Commit `datapackage.lock` with `datapackage.json`. The lock records the selected release and descriptor digest. FDL retains the verified local files in `.fdl/`. Exclude that directory from version control. Keep the source release available for new installations.

### Correct a postal code

In `../places/data/places.csv`, replace the line `0012345,West` with `0012346,West`. Run these commands from `report/`.

```sh
cd ../places
fdl build
fdl tag 1.0.1
fdl publish ../releases/places --tag 1.0.1
cd ../report
fdl preview
```

Run the same query in the preview, then stop it with Ctrl+C. The result still contains both towns. The report uses the release pinned to `1.0.0`.

### Apply the correction

```sh
fdl update geo --from ../releases/places/versions/1.0.1/datapackage.json
fdl preview
```

Run the same query in the preview, then stop it with Ctrl+C. Only `East` remains. Review the change to `datapackage.lock` before committing it. If verification fails, FDL keeps the previous selection. Check the release path and file hashes before retrying.

To reproduce the earlier report, select the retained release explicitly.

```sh
fdl update geo --from ../releases/places/versions/1.0.0/datapackage.json
```

To query a release directly without an FDL project, [attach its descriptor in DuckDB](/integrations/duckdb). Choose the exact version you want to read.
