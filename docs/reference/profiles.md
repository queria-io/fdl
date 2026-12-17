---
title: Table profiles and previews
---

A profile summarizes one table in one release. A reader can open the profile to preview a large table without scanning its rows. Descriptions and column meanings come from [datapackage.json](/guides/metadata).

## Read a profile

For `main.places` in release `1.0.0`, the optional file `profiles/main/places.json` sits under the same release root as `datapackage.json`.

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
    {"name": "town", "type": "string", "null_count": 0, "distinct_count": 2}
  ]
}
```

There are two towns and one postal code. After [the correction](/guides/dependencies), version `1.0.1` has two distinct codes. Reading the old profile alongside the corrected table would give the wrong answer.

## Display rules

- Missing statistics are unknown. Display zero only for a measured zero. Label estimates explicitly. Use exact counts for the fields shown above.
- `values` gives frequencies for a column. A partial list cannot establish that an unlisted value is absent.
- `head` contains preview rows. For maps, `geometry` can include a column name, feature count, bounds, geometry types and a GeoJSON sample. Protect samples and frequencies with the same access controls as the rows.

## Build and reuse

Generate profiles during the build and upload them before publishing the descriptor. Reuse a profile only when the underlying table state, schema and calculation rules match. File statistics can save a scan if they account for the visible rows, including deletions. Distinct counts across files cannot simply be added. Omit expensive optional statistics when exact values are unavailable.

If the profile is missing or stale, omit the preview or query the pinned table with permission. Keep the release fixed throughout the read.
