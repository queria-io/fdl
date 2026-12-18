---
title: Publish open data
---

A city publishes a directory of public libraries every month. Residents can browse branches on a [static site](/guides/site). Researchers can install the same release and count branches by district.

## Publish a monthly directory

1. [Import the CSV](/guides/csv) as `main.libraries`. Store branch IDs as strings to preserve leading zeros.
2. [Document the columns](/guides/metadata). State what counts as a branch, the survey date, the source and the reuse license.
3. [Publish the release](/guides/share) at a versioned URL. Share both the viewer link and the URL of `datapackage.json`.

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

Keep population figures in a separate project. List both releases in the [city catalog](/concepts/catalogs) and [enable Queria sync](/integrations/queria) so readers can find them on the city website and in searches across cities.
