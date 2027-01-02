---
title: Publish census data in versions
description: Make a dataset of two tables, describe it, publish it, and update it year after year, including the mistakes along the way.
---

This tutorial publishes the population of three Japanese cities. You start with one census, add the next one, add a column, and undo a mistake. At the end you have a dataset with five versions, and you know what each kind of change does to its readers. It takes about 20 minutes.

[Getting started](/getting-started) shows the same tools with a single file. Install `fdl` and DuckDB as described [there](/getting-started#install).

## 1. Prepare the data

Make a folder for the tutorial, and save two files in it. End each file with a newline. `cities.csv` lists the cities:

```csv
code,name
01100,Sapporo
08220,Tsukuba
47201,Naha
```

`population.csv` has the residents that the [census of 2020](https://www.stat.go.jp/english/data/kokusei/index.html) counted:

```csv
code,year,population
01100,2020,1973395
08220,2020,241656
47201,2020,317625
```

## 2. Import the tables

```sh
export FDL_AUTHOR_NAME=Alice
mkdir census && cd census
fdl init
fdl table add ../cities.csv
fdl table add ../population.csv
```

```
created ./datapackage.json
added table main.cities
  code  string
  name  string
added table main.population
  code        string
  year        integer
  population  integer
```

`fdl table add` prints what it decided. Each table is named after its file, in the schema `main`. `code` is text, because `01100` would lose its first digit as a number. If a type is not what you want, import the file again with `--type`, such as `--replace --type year=string`.

## 3. Say what the data means

A reader who finds the column `population` cannot tell on which day it was counted. Write that down, in one file for each table. Make a `docs` directory in `census` and save this as `docs/cities.fdl.md`.

```markdown
---
$schema: https://fdl.queria.io/schemas/v2/table.json
table: main.cities
title: Cities
primary_key: [code]
columns:
  - name: code
    description: Five-digit code of the municipality
---
Each row is a city.
```

And this as `docs/population.fdl.md`:

```markdown
---
$schema: https://fdl.queria.io/schemas/v2/table.json
table: main.population
title: Population
primary_key: [code, year]
columns:
  - name: code
    description: Code of the municipality, as in the table cities
  - name: year
    description: Year of the census
  - name: population
    description: Residents on October 1 of that year
---
Each row is the population of a city in a census.
```

`primary_key` names the columns that identify a row. FDL checks it on every commit, which will help in a moment.

Add a title and a license to `datapackage.json`, beside `name`:

```json
"title": "Population of cities",
"licenses": ["CC-BY-4.0"]
```

If you write the title and descriptions in Japanese, add `"language": "ja"` beside `name`.

See what readers will get:

```sh
fdl check
```

```
document README.md
document docs/cities.fdl.md
document docs/population.fdl.md
table	title	columns	described	guide
main.cities	Cities	2	1	yes
main.population	Population	3	3	yes
descriptions checked
```

## 4. Publish the first version

Name the folder to publish to, and see what is left to do:

```sh
fdl host add
fdl status
```

```
added host default: files in site, read at http://localhost:8000/
no commit here yet
host default: no version yet
changes not committed:
  first commit: 2 tables
```

Publish:

```sh
fdl publish -m "Census of 2020"
```

```
first commit: 2 tables
pushed 01a2b551-4afb-778f-8d4c-46e6aec6109b to http://localhost:8000/
published 01a2b551-4afb-778f-8d4c-46e6aec6109b as 1.0.0
```

In a second terminal, open the same project directory and serve only `site` with an HTTP server supporting byte ranges. This example uses Caddy.

```sh
caddy file-server --root site --listen 127.0.0.1:8000
```

## 5. Read it as others will

Resolve the latest release to a fixed manifest and catalog.

```sh
fdl url
```

```json
{
  "version": "1.0.0",
  "commit": "01a2b551-4afb-778f-8d4c-46e6aec6109b",
  "manifest": "http://localhost:8000/datapackage-01a2b551-4afb-778f-8d4c-46e6aec6109b.json",
  "catalog": "http://localhost:8000/rest/01a2b551-4afb-778f-8d4c-46e6aec6109b"
}
```

Start DuckDB and replace the endpoint with your own `catalog` value. Then join the two tables.

```sql
INSTALL iceberg; LOAD iceberg;
ATTACH 'x' AS "census" (TYPE iceberg, ENDPOINT 'http://localhost:8000/rest/01a2b551-4afb-778f-8d4c-46e6aec6109b', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');

SELECT name, year, population
FROM census.main.population JOIN census.main.cities USING (code)
ORDER BY code, year;
```

```
┌─────────┬───────┬────────────┐
│  name   │ year  │ population │
│ varchar │ int64 │   int64    │
├─────────┼───────┼────────────┤
│ Sapporo │  2020 │    1973395 │
│ Tsukuba │  2020 │     241656 │
│ Naha    │  2020 │     317625 │
└─────────┴───────┴────────────┘
```

## 6. Add the next census

Exit DuckDB with `.quit`. Append the results of 2025. Here the command runs twice by accident, as it can in a script:

```sh
printf '01100,2025,1961996\n08220,2025,268832\n47201,2025,310705\n' >> ../population.csv
printf '01100,2025,1961996\n08220,2025,268832\n47201,2025,310705\n' >> ../population.csv
fdl table add ../population.csv --replace
fdl publish -m "Add the census of 2025"
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
  rows: 3 -> 9
error: primary keys do not identify rows: correct the data or the declaration
  population: 3 values of (code, year) repeat, in 6 rows, such as (01100, 2025), (08220, 2025), (47201, 2025)
```

The primary key caught it: each city has two rows for 2025. Nothing was committed. Remove the last three lines of the file and import it again:

```sh
head -n 7 ../population.csv > ../fixed.csv && mv ../fixed.csv ../population.csv
fdl table add ../population.csv --replace
fdl publish -m "Add the census of 2025"
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
  rows: 9 -> 6
patch  main.population: data changed, 3 to 6 rows
pushed 01a2b551-5741-752f-9002-9f078ba070c4 to http://localhost:8000/
published 01a2b551-5741-752f-9002-9f078ba070c4 as 1.0.1
```

Only the data changed, so the version is `1.0.1`. Queries that readers wrote for `1.0.0` keep working, and now return more rows.

## 7. Add a column

The census counts households too. Replace `../population.csv` with these rows.

```csv
code,year,population,households
01100,2020,1973395,969161
08220,2020,241656,110490
47201,2020,317625,144355
01100,2025,1961996,998412
08220,2025,268832,125584
47201,2025,310705,152144
```

```sh
fdl table add ../population.csv --replace
fdl publish -m "Add households"
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
  households  integer
  rows: 6 -> 6
  added column households (BIGINT)
minor  main.population.households: column added
patch  main.population: data changed, still 6 rows
pushed 01a2b551-5a5c-72e6-b692-301d54b0d858 to http://localhost:8000/
published 01a2b551-5a5c-72e6-b692-301d54b0d858 as 1.1.0
```

A new column makes a minor version. Removing a column, or changing its type, would make a major version, `2.0.0`, which tells readers to look at their queries.

## 8. Undo a mistake

Suppose that the next file you get lacks a city, and that you publish it without looking:

```sh
grep -v '^47201' ../population.csv > ../bad.csv
fdl table add ../bad.csv --name population --replace
fdl publish -m "Update"
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
  households  integer
  rows: 6 -> 4
patch  main.population: data changed, 6 to 4 rows
pushed 01a2b551-5df4-72ef-8d5e-61c30174908d to http://localhost:8000/
published 01a2b551-5df4-72ef-8d5e-61c30174908d as 1.1.1
```

`6 to 4 rows` is not what you expected. A published version never changes, so you do not edit it. Publish the content of the last good version again, under a new number:

```sh
fdl restore 1.1.0 -m "1.1.1 lost Naha"
fdl publish
```

```
01a2b551-5e6d-74c7-8aaf-6a859373679c
pushed 01a2b551-5e6d-74c7-8aaf-6a859373679c to http://localhost:8000/
published 01a2b551-5e6d-74c7-8aaf-6a859373679c as 1.1.2
```

`fdl restore` restores the working DuckLake and leaves the source CSV alone. To check that the good CSV matches the restored table, import it again and inspect the status.

```sh
fdl table add ../population.csv --replace
fdl status
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
  households  integer
  rows: 6 -> 6
commit 01a2b551-5e6d-74c7-8aaf-6a859373679c  1.1.1 lost Naha
host default: published as 1.1.2, the latest
nothing to commit
```

## 9. Look back

```sh
fdl log
```

```
1.1.2  01a2b551-5e6d-74c7-8aaf-6a859373679c  2026-12-27T02:25:38Z
1.1.1  01a2b551-5df4-72ef-8d5e-61c30174908d  2026-12-27T02:25:38Z
1.1.0  01a2b551-5a5c-72e6-b692-301d54b0d858  2026-12-27T02:25:37Z
1.0.1  01a2b551-5741-752f-9002-9f078ba070c4  2026-12-27T02:25:36Z
1.0.0  01a2b551-4afb-778f-8d4c-46e6aec6109b  2026-12-27T02:25:33Z
```

Every version can still be read. Someone who cites `1.0.0` in a report gets the same three rows for as long as you keep it:

```sh
fdl url 1.0.0
```

```json
{
  "version": "1.0.0",
  "commit": "01a2b551-4afb-778f-8d4c-46e6aec6109b",
  "manifest": "http://localhost:8000/datapackage-01a2b551-4afb-778f-8d4c-46e6aec6109b.json",
  "catalog": "http://localhost:8000/rest/01a2b551-4afb-778f-8d4c-46e6aec6109b"
}
```

`fdl diff` tells a reader what happened since:

```sh
fdl diff 1.0.0 latest
```

```
minor  main.population.households: column added
patch  main.population: data changed, 3 to 6 rows
```

Stop Caddy with Ctrl+C in the second terminal.

## Next steps

You published to a folder on your computer. To put the same dataset on the internet, only the host changes:

- [Publish on GitHub Pages](/guides/github-pages) needs only a GitHub repository, and updates the data every day
- [Hosts](/guides/publishing#hosts) covers S3-compatible storage

The descriptions can say more: [who may use the data](/guides/publishing#licenses), [what a code identifies](/guides/publishing#identifiers), and [which years and places it covers](/guides/publishing#coverage).
