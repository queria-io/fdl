---
title: Publish tables built by dbt
description: Include DuckLake tables built by dbt in an FDL package.
---

Configure your dbt target to write to a dedicated DuckLake catalog containing only the tables you intend to publish. This example assumes an initialized FDL package in the dbt project directory and a DuckLake catalog at `metadata.db`.

```sh
dbt build
fdl config ducklake metadata.db --path tables/
fdl check
fdl status
```

`--path` sets the data prefix on the destination. FDL saves the settings locally. After subsequent builds, run `fdl check` and `fdl status` to review changes.

You can add descriptions and keys in optional [metadata files](/guides/metadata). To reuse dbt metadata, generate `*.fdl.yml` from `target/manifest.json` in your build. To distribute SQL, explicitly list the files you want to share in `resources`.

For a first release to a local directory, run the following commands.

```sh
fdl host add ../site
fdl publish -m "Monthly sales"
```
