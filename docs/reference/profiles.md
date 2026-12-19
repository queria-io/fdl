---
title: Table profiles and previews
---

FDL stores statistics and sample rows for each table in a profile with the commit. The [catalog](/reference/catalog) uses the profile to show row counts and sample values without reading the entire table. Table and column descriptions come from [datapackage.json](/guides/metadata).

## Read a profile

For version `1.0.0` of [the CSV example](/guides/csv), the profile for `main.places` is at `profiles/main/places.json` relative to the release’s `datapackage.json`.

```json
{
  "rows": 2,
  "columns": [
    {
      "name": "postal_code",
      "type": "string",
      "null_count": 0,
      "distinct_count": 1,
      "values": [{"value": "0012345", "count": 2}]
    },
    {
      "name": "town",
      "type": "string",
      "null_count": 0,
      "distinct_count": 2,
      "values": [
        {"value": "East", "count": 1},
        {"value": "West", "count": 1}
      ]
    }
  ],
  "head": [
    {"postal_code": "0012345", "town": "East"},
    {"postal_code": "0012345", "town": "West"}
  ]
}
```

Both towns have the postal code `0012345`, so `distinct_count` for `postal_code` is 1. In [the corrected release](/guides/dependencies) `1.0.1`, West’s code changes to `0012346`. The table still has two rows, but now has two distinct codes.

| Field | Meaning |
| --- | --- |
| `rows` | Total rows after applying deletions |
| `null_count` | Rows with a null in this column |
| `distinct_count` | Number of distinct non-null values |
| `values` | Values and their frequencies. The list may be partial. |
| `head` | Sample rows for the preview. Row order is not guaranteed. |

For maps, `geometry` can include a column name, feature count, bounds, geometry types and a GeoJSON sample. Samples and frequencies can reveal source values. Apply the same access controls to profiles as to their tables.

## Display in the catalog

The catalog shows only statistics for the selected commit or release. It labels estimates and omits missing statistics instead of displaying zero. It never scans a table automatically to fill gaps. To get an exact count, run a SQL query on the selected table.

## Build and reuse

[`fdl build` and `fdl commit`](/reference/cli#fdl-build) include profiles by default. `fdl preview` displays the saved results.

This example omits statistics and sample rows from the first commit and adds them to the next one.

```sh
fdl build --no-profile
fdl profile
fdl commit
fdl preview
```

`fdl profile` generates statistics and sample rows in the workspace. If you skip this step, `fdl commit` generates missing profiles. Earlier commits and tags remain unchanged. To distribute the new profiles, [tag and publish the new commit](/guides/share).

`--no-profile` excludes even previously generated profiles from that commit. Search indexes are independent. Use `fdl index` to generate configured indexes and `--no-index` on build or commit to exclude them.

FDL reuses a profile only when the table state, column definitions, settings and calculation method match. Counts based on file statistics must account for deletions. Values can occur in multiple files, so adding individual files’ `distinct_count` values can overcount them.
