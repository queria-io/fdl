---
title: Generate a CSV with a script
---

Count towns by postal code in the [sample CSV](/guides/csv) and distribute only the counts. This example uses the Python 3 standard library.

## Count towns

Run `fdl init town_counts`. Copy the input `places.csv` into `town_counts/` and save this code there as `count_towns.py`.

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

Replace `town_counts/datapackage.json` with the following. Use `python3` if your system requires it.

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "town_counts",
  "fdl:scripts": {
    "build": "python count_towns.py"
  },
  "resources": [
    {
      "name": "main.town_counts",
      "type": "table",
      "format": "csv",
      "path": "town_counts.csv",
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

## Run the script

FDL runs commands in the project root using the system shell. Review scripts before running them.

```sh
cd town_counts
fdl run build
```

`fdl run build` runs only the script. Check for `0012345,2` in `town_counts.csv`. No commit is created.

```sh
fdl build
fdl preview
```

`fdl build` checks dependencies and runs the same script again. It imports the output, validates it and saves a commit. For routine builds, skip the separate script run. The release descriptor omits scripts.

If you add a script called `test`, run it with `fdl run test`. The built-in `fdl test` checks declared outputs without running scripts.

See [dbt](/integrations/dbt) for a Parquet example.
