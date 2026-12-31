# Legacy CLI outputs

These are the files needed to continue a published 1.0.0 from the FDL CLI
2.0.0-alpha.8 and 2.0.0-rc.1 release binaries and the 2.0.0-rc.2 source
at 0462d8a. The descriptors, version indexes, saved DuckLake catalogs and
release records are unmodified. The common data, delete Parquet, profiles
and guide are shared. The separate `published/<version>/` trees contain Iceberg and REST
catalogs for the repeated push and publish test. The other tests omit
them so that table files can only be recovered from the descriptor.

To regenerate these trees, use the corresponding original CLI with the
fixture descriptor as `.fdl/commits/<id>/datapackage.json` and the fixture
site as the local store at `https://example.com/shop/`. Run `fdl push <id>`
and copy the resulting `catalog/` and `rest/` directories.

Each version initialized a dataset named shop. All three started from the
same DuckLake input created with DuckDB 2.0.1:

```sql
LOAD ducklake;
ATTACH 'ducklake:catalog.db' AS l (DATA_PATH 'tables/', DATA_INLINING_ROW_LIMIT 0);
CREATE TABLE l.main.plain AS SELECT range AS id FROM range(3);
CREATE TABLE l.main.trimmed AS SELECT range AS id FROM range(3);
DELETE FROM l.main.trimmed WHERE id = 1;
DETACH l;
```

Copy catalog.db to metadata.db and tables/ into each dataset. Use the
fdl:ducklake and fdl:publish settings in legacy.rs, commit with message
First as Tester and publish to an empty local folder. The UUIDs and hashes
of freshly generated fixtures will differ. Keep each release and its data
together when replacing a fixture.
