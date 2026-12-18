---
title: Get a dataset
---

`fdl install` adds a dataset to the current directory. You can skip `fdl init`.

## Choose a source

In `example/coffee_shop`, `example` is the publisher handle and `coffee_shop` is the dataset name.

```sh
fdl install example/coffee_shop
```

For a local file, start a relative path with `./` or `../`, as in `./example/coffee_shop/datapackage.json`.

## Choose a version

Append `@VERSION` to the dataset name to get a specific version from [queria.io](/integrations/queria).

```sh
fdl install example/coffee_shop@1.0.0
```

If you omit the version, the first install selects the publisher’s default. You can also pass an HTTPS URL or local path to a release’s `datapackage.json`.

## Choose an alias

Use `--as` to distinguish datasets with the same name. Try this example in a separate empty directory.

```sh
fdl install example/coffee_shop@1.0.0 --as cafe
fdl duckdb --ui
```

Use the alias in place of the dataset name in your query.

```sql
SELECT * FROM cafe.main.sales
```

FDL records the selected version and source in [datapackage.lock](/spec/lock). You keep that version until you [update the dependency](/guides/dependencies).

## When dataset names collide

Without `--as`, SQL uses the dataset name. These two datasets have different publishers but share the name `population`.

```sh
fdl install tokyo/population
fdl install osaka/population
```

The second command fails with this message.

```text
Error: Dataset name 'population' is already in use by 'tokyo/population'.

Use an alias to install both datasets:
  fdl install osaka/population --as osaka_population
```

`datapackage.lock` stays unchanged. Retry with an unused alias for the Osaka dataset.

```sh
fdl install osaka/population --as osaka_population
fdl duckdb --ui
```

The Tokyo dataset keeps its original name. If both datasets contain `main.population`, query them separately in DuckDB UI.

```sql
SELECT * FROM population.main.population;
SELECT * FROM osaka_population.main.population;
```

## Compare two versions of a dataset

In an empty directory, give each version of `tokyo/population` its own alias.

```sh
fdl install tokyo/population@1.0.0 --as population_v1
fdl install tokyo/population@2.0.0 --as population_v2
fdl duckdb --ui
```

If the columns have the same order and types in both versions, run this query to see rows that appear only in the newer version.

```sql
SELECT * FROM population_v2.main.population
EXCEPT ALL
SELECT * FROM population_v1.main.population;
```

If the population of a district rose from 100 to 105, the result includes the row with 105. Swap the two queries to see the old row with 100 and any deleted rows. `EXCEPT ALL` preserves differences in duplicate counts.

Both installs specify a version, so [bulk and individual updates](/guides/dependencies) leave both versions in place.
