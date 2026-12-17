---
title: FDL · Frozen Data Lake
---

FDL turns data files and SQL models into a static database you can share. Readers query tables by name without running a database server.

## How FDL works

1. Give each table a name and define its columns. Build from a CSV or use your existing dbt models.
2. Package the tables and their descriptions together, assign a version and share the files through a local folder or object storage.
3. Install a version under a name you choose. Run SQL locally and decide when to update.

## Query a table by name

Suppose you install an inventory package as `warehouse`. To find out how many pens are in stock, query the `stock` table in the `main` schema.

```sql
SELECT quantity
FROM warehouse.main.stock
WHERE item = 'pen'
```

Version `1.0.0` returns `12`. The author publishes version `1.0.1` with 8 pens in stock. The same query still returns `12` until you update to `1.0.1`, when it returns `8`.

## Where to start

- [Build a static site with sample data](/getting-started) or [use a dbt project](/guides/dbt).
- [Describe tables and columns](/guides/metadata) and [share a release](/guides/share).
- [Install and update a package](/guides/dependencies) or [join two packages](/guides/join).
- [Learn how builds and releases work](/concepts/storage).
