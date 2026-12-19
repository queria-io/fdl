---
title: dbt
---

Export the results of an existing dbt model to Parquet and package them with FDL. Readers can use the results without running dbt.

## Check your dbt environment

This example uses dbt Core, dbt-duckdb and the Python `duckdb` package. Make sure you can run `dbt` and `python3` from the directory containing `dbt_project.yml`.

Configure dbt to use `warehouse.duckdb` at the project root. The `town_counts` model creates `main.town_counts` with the same columns as the [town count example](/guides/scripts), a text postal code (`postal_code`) and an integer count (`towns`).

## Export the model result to Parquet

Save `build_dbt.py` next to `dbt_project.yml`.

```python
from subprocess import run

import duckdb

run(["dbt", "build", "--select", "+town_counts"], check=True)
with duckdb.connect("warehouse.duckdb", read_only=True) as db:
    db.execute("""
        COPY (SELECT postal_code, towns FROM main.town_counts)
        TO 'town_counts.parquet' (FORMAT PARQUET)
    """)
```

## Register the script and its output

Create `datapackage.json` in the same directory. Set `build` in [`fdl:scripts`](/reference/project#fdlscripts) to the command and `path` in `resources` to the file the script generates.

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "town_counts",
  "fdl:scripts": {
    "build": "python3 build_dbt.py"
  },
  "resources": [
    {
      "name": "main.town_counts",
      "type": "table",
      "format": "parquet",
      "path": "town_counts.parquet",
      "schema": {
        "fields": [
          {"name": "postal_code", "type": "string"},
          {"name": "towns", "type": "integer"}
        ]
      }
    }
  ]
}
```

## Build and check the result

```sh
fdl build
fdl preview
```

`fdl build` runs `build_dbt.py` once. The script runs `dbt build` and exports the results to Parquet on success. FDL imports that file, checks column names and types, and commits the dataset.

If dbt fails, the script stops before export. Even if an older Parquet file remains, `fdl build` skips the import and preserves the previous commit.

Open the URL printed by `fdl preview` and run this query in the SQL editor.

```sql
SELECT postal_code, towns
FROM main.town_counts
ORDER BY postal_code;
```

Press Ctrl+C in the terminal to stop the preview.

## Inspect Parquet before committing

Use these steps in place of `fdl build`.

1. Run `fdl run build` to execute only the script. If it succeeds, inspect `town_counts.parquet`.
2. Run `fdl test` to validate the file’s column names and types. This skips dbt tests.
3. Run `fdl commit` to import, validate and save the file you inspected.

Running `fdl build` here would run dbt again.
