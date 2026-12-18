---
title: dbt
---

Build an existing dbt model and export its result to Parquet. FDL runs the command in [`fdl:scripts`](/guides/scripts) and reads the file listed in `resources`.

This example uses dbt Core, dbt-duckdb and the DuckDB Python package. Configure dbt to build `main.town_counts` in `warehouse.duckdb` at the project root, with a text postal code and an integer town count.

## Export the model result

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

Create `datapackage.json` in the same directory.

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "town_counts",
  "fdl:scripts": {
    "build": "python build_dbt.py"
  },
  "resources": [
    {
      "name": "main.town_counts",
      "type": "table",
      "format": "parquet",
      "path": "town_counts.parquet",
      "schema": {
        "fields": [
          {
            "name": "postal_code",
            "type": "string"
          },
          {
            "name": "towns",
            "type": "integer"
          }
        ]
      }
    }
  ]
}
```

```sh
fdl build
fdl preview
```

If dbt fails, the script stops before exporting and FDL keeps the previous commit. Keep dbt settings and credentials out of the release.
