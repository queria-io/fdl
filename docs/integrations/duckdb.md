---
title: DuckDB
---

The FDL extension lets DuckDB open a dataset directly. You can join its tables to local data without installing the FDL CLI or creating a project. For a browser-only walkthrough, use [the sample preview](/getting-started).

The extension is not yet published. The examples below specify the DuckDB interface for the extension release.

## Load the extension

Install the [community extension](https://duckdb.org/docs/current/extensions/community_extensions) once for your DuckDB version. Load it in each new session.

```sql
INSTALL fdl FROM community;
LOAD fdl;
```

## Open a local release

Run `fdl publish ../releases/coffee_shop --tag 1.0.0` in the `coffee_shop/` project from [Getting Started](/getting-started). Start DuckDB in the same directory and attach the [release descriptor](/spec/).

```sql
ATTACH '../releases/coffee_shop/versions/1.0.0/datapackage.json' AS cafe (TYPE fdl);
SELECT product, units, revenue
FROM cafe.main.sales
ORDER BY revenue DESC;
```

Latte leads with 15 dollars, followed by Espresso with 12. The alias `cafe` belongs to this connection. The release supplies `main.sales`. DuckDB runs the SQL. The attached dataset is read-only.

## Open a remote release

Choose one of the following alternatives. Replace example URLs and handles with real ones. Run `DETACH cafe;` before reusing the alias. The same SELECT works for each source.

A direct HTTPS URL bypasses the registry. For a [self-hosted site](/guides/site), use the descriptor under `dataset/`.

```sql
ATTACH 'https://example.org/coffee_shop/1.0.0/dataset/datapackage.json'
AS cafe (TYPE fdl);
```

For a reproducible report, specify an exact [registry release](/spec/registry). The extension uses queria.io by default. Set `REGISTRY` explicitly for another service.

```sql
ATTACH '@example/coffee_shop@1.0.0' AS cafe (TYPE fdl);
```

```sql
ATTACH '@example/coffee_shop@1.0.0' AS cafe
(TYPE fdl, REGISTRY 'https://registry.example.org');
```

For exploration, omit the version if the registry offers a default release. DuckDB keeps that selection until you detach. If no default exists, supply a version.

```sql
ATTACH '@example/coffee_shop' AS cafe (TYPE fdl);
```

## Session or project?

`ATTACH` reads one release without writing a project lock or adding aliases from the current directory. To keep a dependency across builds, use [`fdl install`](/guides/dependencies). To join two releases directly, attach each under a different alias.
