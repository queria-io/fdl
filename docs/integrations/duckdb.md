---
title: DuckDB
---

Open [installed datasets](/guides/install) with `fdl duckdb`. In an existing DuckDB session, you can also [attach a release with the FDL extension](#attach-a-release-with-the-fdl-extension).

## Open installed datasets

Run this command where you installed `coffee_shop` in [Getting Started](/getting-started). If you’re starting from scratch, run `fdl install example/coffee_shop` in an empty directory first.

```sh
fdl duckdb
```

The DuckDB shell opens with the versions recorded in [datapackage.lock](/spec/lock) attached read-only. Run this query directly.

```sql
SELECT product, units, revenue
FROM coffee_shop.main.sales
ORDER BY revenue DESC;
```

`coffee_shop` is the dataset name in your project and `main.sales` is the table name. If you [installed with an alias](/guides/install) using `--as cafe`, use `cafe.main.sales`.

### Use the browser interface

To open DuckDB UI instead of the shell, run this command in your terminal.

```sh
fdl duckdb --ui
```

Your local DuckDB instance executes the SQL you enter in the browser with the same datasets attached as in the shell. Loading the UI may require network access. Press Ctrl+C in the terminal to stop it.

To inspect a commit you built locally, use [`fdl preview`](/reference/cli#fdl-preview).

## Attach a release with the FDL extension

With the FDL extension installed in DuckDB, you can open a release without the FDL CLI or a project. Load the extension in each session.

```sql
LOAD fdl;
```

### Open a release from a registry

Attach a release from [queria.io](/integrations/queria) under the alias `cafe`.

```sql
ATTACH 'example/coffee_shop@1.0.0' AS cafe (TYPE fdl);

SELECT product, units, revenue
FROM cafe.main.sales
ORDER BY revenue DESC;
```

`ATTACH` opens the release read-only without reading or writing `datapackage.lock`. Omit `@1.0.0` to select the registry’s default release at connection time. If there’s no default, specify a version.

The selected version stays fixed until you detach. Before reusing `cafe` in the examples below, run this command.

```sql
DETACH cafe;
```

The extension ignores [CLI registry settings](/reference/configuration). For another registry, specify `REGISTRY`.

```sql
ATTACH 'example/coffee_shop@1.0.0' AS cafe
(TYPE fdl, REGISTRY 'https://registry.example.org');
```

### Open a URL or local path

Specifying a release’s `datapackage.json` directly bypasses the registry. You cannot combine a URL or path with `REGISTRY`.

For a [static site exported](/guides/site) with its public HTTPS URL in `--base-url`, use the site’s `dataset/datapackage.json`. Replace the example URL with the actual address.

```sql
ATTACH 'https://data.example.org/coffee_shop/1.0.0/dataset/datapackage.json'
AS cafe (TYPE fdl);
```

For a local release, use an absolute path or a relative path starting with `./` or `../`. For example, [save a release](/guides/share) from the [coffee_shop project you built](/guides/create). Skip the first command if you already tagged the commit as `1.0.0`.

```sh
fdl tag 1.0.0
fdl publish ../releases/coffee_shop --tag 1.0.0
```

Start DuckDB in the same directory, run `LOAD fdl;`, then attach the release.

```sql
ATTACH '../releases/coffee_shop/versions/1.0.0/datapackage.json' AS cafe (TYPE fdl);
```
