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
