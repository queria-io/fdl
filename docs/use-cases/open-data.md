---
title: Publish open data
---

A city publishes a directory of public libraries each month. Residents can look up names and addresses in a browser. Researchers can repeat a count using the exact release they used for a study.

## Prepare the first directory

As the city’s publisher, create a project for the [library CSV](/guides/csv).

```sh
fdl init libraries
cd libraries
```

Save `libraries.csv` in `libraries/`. Give each location, including each branch, its own row.

```csv
library_code,name,district,address
001,Central Library,North,1 Central St
002,North Branch,North,2 North St
003,South Branch,South,3 South St
```

Register `library_code` as a string to preserve leading zeros.

```sh
fdl add libraries.csv --table main.libraries --type library_code=string
```

[Document the table and columns](/guides/metadata), including how you count branches and the survey date. Include the source and reuse license.

## Check the counts and publish

```sh
fdl build
fdl preview
```

Open the printed URL. In the SQL editor, compare the district totals with the source.

```sql
SELECT district, count(*) AS libraries_count
FROM main.libraries
GROUP BY district
ORDER BY district;
```

The sample has two libraries in North and one in South. Press Ctrl+C in the terminal to stop the preview.

This example publishes to [queria.io](/integrations/queria) under the city’s handle, `city`. Substitute your own handle and [check the registry and publishing permissions](/guides/registry) first.

```sh
fdl tag 1.0.0
fdl publish city/libraries --tag 1.0.0
```

If the command returns `pending`, wait for review. After approval and deployment, the directory appears in the [city’s catalog](/concepts/catalogs). Link to the entry from the city website so residents can browse the directory without installing FDL.

Publish population data from a separate project as `city/population` to list it in the same catalog.

## Use the same release for research

In an empty directory, install the version for the study and open [DuckDB UI](/integrations/duckdb).

```sh
fdl install city/libraries@1.0.0
fdl duckdb --ui
```

Prefix the table name with the installed dataset name, `libraries`.

```sql
SELECT district, count(*) AS libraries_count
FROM libraries.main.libraries
GROUP BY district
ORDER BY district;
```

Save the query and [datapackage.lock](/spec/lock) together.

## Publish the next month’s directory

As the publisher, update `libraries.csv` and the survey date in the same project. If the columns stay the same, you only need `fdl add` once. Repeat `fdl build` and `fdl preview` to check the counts, then publish under a new tag.

```sh
fdl tag 1.1.0
fdl publish city/libraries --tag 1.1.0
```

Publish corrections as new versions too. Keep earlier releases available so researchers who pinned `1.0.0` can use it until they [switch versions](/guides/dependencies).
