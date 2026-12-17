---
title: Export the preview as a static site
---

Share a URL where readers can browse tables and run SQL without installing FDL. The site runs the same viewer as `fdl preview`. A static file host serves the page and data. Queries run in the reader’s browser.

## Check the viewer locally

From the [coffee_shop project](/getting-started), run:

```sh
fdl build
fdl preview
```

Open the printed URL. Select `main.sales` to inspect the columns and sample rows. Run this query in the SQL editor.

```sql
SELECT product, units, revenue FROM main.sales ORDER BY revenue DESC
```

Version `1.0.0` returns Latte and Espresso. Stop the preview with Ctrl+C in your terminal.

## Export the page and data together

```sh
fdl export --site
```

```text
site/
├── index.html
├── assets/
└── dataset/
    ├── datapackage.json
    └── tables/
```

Serve the entire `site/` directory over HTTP or HTTPS. Open the page and repeat the query. The same two products should appear with the preview stopped. Relative links also work under a path such as `/coffee_shop/1.0.0/`.

The export includes the viewer, its query engine and the complete local release. Anyone who can fetch these files can download all the data, including columns hidden in the UI. Check redistribution rights and access settings before sharing. Exporting creates local files only.

To let other projects install the bundled dataset over HTTPS, set `--base-url` when exporting. [Register a published dataset by name](/guides/registry).

## Reuse a published release

For large datasets, [publish the release](/guides/share) first. Replace the example URL with its versioned descriptor.

```sh
fdl export --site --from https://data.example.org/coffee_shop/1.0.0/datapackage.json
```

The site records the URL and descriptor digest instead of bundling `dataset/`. Readers need access to the original release. Keep its files available. The viewer rejects a changed descriptor and never switches to a newer version on its own.

For cross-origin reads, allow the site origin to fetch the descriptor and all referenced files via CORS. Check [HTTP Range responses](/guides/share) on the data host. A query may still scan the entire table.

## What readers see

Both views show the dataset name and version, table list, column types, sample rows and a read-only SQL editor. They show descriptions and [statistics](/reference/profiles) when the release provides them. Full-text search requires a compatible index for that release.

Local preview can also query installed dependencies. Export includes only the selected release. To share a join, build its result as a table in the release. Local credentials, working files and SQL editor history stay on your machine.
