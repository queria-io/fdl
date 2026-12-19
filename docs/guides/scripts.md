---
title: Generate a CSV with a script
---

Count towns by postal code using `places.csv` from the [CSV guide](/guides/csv). Python writes the counts to `town_counts.csv`. Register only that output file with FDL.

## Create a project for the counts

This example uses the Python 3 standard library. Stop the preview with Ctrl+C and run these commands from `places/`.

```sh
cd ..
fdl init town_counts
cd town_counts
cp ../places/data/places.csv .
```

## Write the script

Save the following code as `count_towns.py` in `town_counts/`. The source CSV has one row per town, so the script counts rows for each postal code.

```python
import csv
from collections import Counter

with open("places.csv", encoding="utf-8", newline="") as source:
    counts = Counter(row["postal_code"] for row in csv.DictReader(source))

with open("town_counts.csv", "w", encoding="utf-8", newline="") as output:
    writer = csv.writer(output)
    writer.writerow(["postal_code", "towns"])
    writer.writerows(sorted(counts.items()))
```

## Run the script during the build

Replace `datapackage.json` in `town_counts/` with the following. Set `build` in [`fdl:scripts`](/reference/project#fdlscripts) to the command to run and `path` in `resources` to the file it generates. If you start Python 3 with `python`, replace `python3` with `python`.

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "town_counts",
  "fdl:scripts": {
    "build": "python3 count_towns.py"
  },
  "resources": [
    {
      "name": "main.town_counts",
      "type": "table",
      "format": "csv",
      "path": "town_counts.csv",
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

FDL runs commands from the project root using the system shell. Review commands and scripts before building someone else’s project.

```sh
fdl build
fdl preview
```

`fdl build` runs `count_towns.py` once and imports the generated CSV. If the column names and types pass validation, FDL saves `main.town_counts` in a local commit. The release excludes the original `places.csv` and the script.

Open the URL printed by `fdl preview` and run this query in the SQL editor.

```sql
SELECT postal_code, towns
FROM main.town_counts
ORDER BY postal_code;
```

East and West share a postal code in the original sample, so the query returns one row.

| postal_code | towns |
| --- | ---: |
| `0012345` | 2 |

Press Ctrl+C in the terminal to stop the preview.

## Inspect the CSV before committing

To inspect the generated file yourself, use these steps in place of `fdl build`.

1. Run `fdl run build` to execute just the script.
2. Inspect `town_counts.csv`. Run `fdl test` to check the column names and types without committing.
3. Run `fdl commit` to import, validate and save the CSV you inspected.

Neither `fdl test` nor `fdl commit` runs scripts. If you define a custom `test` script, use `fdl run test` to run it.

See [dbt](/integrations/dbt) for a Parquet example.
