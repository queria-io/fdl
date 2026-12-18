---
title: Publish open data
---

A city publishes a directory of public libraries every month. Residents can browse branches in a [catalog](/concepts/catalogs). Researchers can install the same release and count branches by district.

## Publish a monthly directory

1. [Import the CSV](/guides/csv) as `main.libraries`. Store branch IDs as strings to preserve leading zeros.
2. [Document the columns](/guides/metadata). State what counts as a branch, the survey date, the source and the reuse license.
3. [Publish to a registry](/guides/registry) as `@city/libraries`. Share the link to the catalog entry.

## Check the published data

Open the viewer as a visitor and compare the district totals with the source. This example assumes one row per branch.

```sql
SELECT district, count(*) AS branches
FROM main.libraries
GROUP BY district
ORDER BY district
```

For a correction, publish a new version. Keep the original files available so readers can reproduce earlier reports.

## Listing the city’s datasets together

Keep population figures in a separate project. Publish `@city/population` to the same registry. Both datasets appear in the [city catalog](/concepts/catalogs) automatically.
