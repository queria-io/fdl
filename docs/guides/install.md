---
title: Get a dataset
---

In your project directory, get the coffee shop dataset from [queria.io](/integrations/queria) and open DuckDB UI. You can skip `fdl init` and `fdl build`.

```sh
fdl install example/coffee_shop
fdl duckdb --ui
```

`example` is the publisher handle and `coffee_shop` is the dataset name. In SQL, omit the handle and use `dataset.schema.table`.

```sql
SELECT * FROM coffee_shop.main.sales;
```

`fdl install` records the selected version and source in [datapackage.lock](/spec/lock) in the current directory. You keep that version until you [update the dependency](/guides/dependencies).

Press Ctrl+C in the terminal to stop DuckDB UI before running the next commands.

## Choose a version

If you omit the version, the first install selects the publisher’s default. If there is no default or you need a particular release, append a version such as `@1.0.0`.

Add version `1.0.0` in the same directory. Since `coffee_shop` is already in use, give this installation a SQL alias with `--as`.

```sh
fdl install example/coffee_shop@1.0.0 --as cafe
fdl duckdb --ui
```

```sql
SELECT * FROM cafe.main.sales;
```

Running `fdl update` updates `coffee_shop` to the current default. The alias `cafe` stays at `1.0.0`.

## Choose a source

To try an alternative source, run one of the following examples in a separate empty directory.

### Another registry

Pass the [registry URL](/reference/configuration) with `--registry`. Replace the URL and dataset identifier with your own.

```sh
fdl install city/population --registry https://registry.example.org
```

### HTTPS URL or local path

Point directly to a release’s `datapackage.json` to bypass the registry.

```sh
fdl install https://fdl.queria.io/examples/coffee_shop/1.0.0/datapackage.json
```

For a local release, use an absolute path or a relative path starting with `./` or `../`.

```sh
fdl install ../releases/coffee_shop/versions/1.0.0/datapackage.json
```

URLs and paths also pin the release. Use [`fdl update` with `--from`](/guides/dependencies) to switch versions.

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

If the columns have the same order and types in both versions, run this query to see new rows and the updated values of changed rows.

```sql
SELECT * FROM population_v2.main.population
EXCEPT ALL
SELECT * FROM population_v1.main.population;
```

If the population of a district rose from 100 to 105, the result includes the row with 105. Swap the two queries to see the old row with 100 and any deleted rows. `EXCEPT ALL` preserves differences in duplicate counts.

Both installs specify a version, so [bulk and individual updates](/guides/dependencies) leave both versions in place.
