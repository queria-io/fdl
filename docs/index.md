---
title: FDL · Frozen Data Lake
---

FDL turns data files and SQL models into a static database you can share. Readers query tables by name without running a database server.

## How FDL works

1. Give each table a name and define its columns. Build from a CSV or use your existing dbt models.
2. Package the tables and their descriptions together, assign a version and share the files through a local folder or object storage.
3. Install a version under a name you choose. Run SQL locally and decide when to update.

## Query a table by name

Suppose you install a town directory as `geo`. To look up a postal code, query the `places` table in the `main` schema.

```sql
SELECT town
FROM geo.main.places
WHERE postal_code = '0012345'
ORDER BY town
```

In the example, version `1.0.0` returns East and West. The author corrects West’s postal code in `1.0.1`. The same query still returns both towns until you update. You never need the original CSV path or delimiter.

## Where to start

- [Build your first package from a CSV](/getting-started) or [use a dbt project](/guides/dbt).
- [Describe tables and columns](/guides/metadata) and [share a release](/guides/share).
- [Install and update a package](/guides/dependencies) or [join two packages](/guides/join).
- [Learn how builds and releases work](/concepts/storage).
