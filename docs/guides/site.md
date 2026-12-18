---
title: Export the preview as a static site
---

Share a URL where readers can browse tables and run SQL without installing FDL. The site runs the same viewer as `fdl preview`. A static file host serves the page and data. Queries run in the reader’s browser.

## Check the viewer locally

Preview the current commit in the [coffee_shop project](/getting-started).

```sh
fdl preview
```

Open the printed URL. Select `main.sales` to inspect the columns and sample rows. Run this query in the SQL editor.

```sql
SELECT product, units, revenue FROM main.sales ORDER BY revenue DESC
```

The sample returns Latte and Espresso. Stop the preview with Ctrl+C in your terminal.

## Bundle the viewer and data

If the reviewed commit has no tag yet, run `fdl tag 1.0.0`. The export writes the selected tag to `version` in `site/dataset/datapackage.json`.

```sh
fdl export --site --tag 1.0.0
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

The export includes the viewer, [FDL.js and Icebird](/reference/catalog), and the complete local release. Anyone who can fetch these files can download all the data, including columns hidden in the UI. Check redistribution rights and access settings before sharing. Exporting creates local files only.

To let other projects install the bundled dataset over HTTPS, set `--base-url` when exporting. You can also [publish the tagged dataset to a registry](/guides/registry).

## Reuse a published release

For large datasets, [publish the release](/guides/share) first. Replace the example URL with its versioned descriptor.

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

The site records the URL and descriptor digest instead of bundling `dataset/`. Readers need access to the original release. Keep its files available. The viewer rejects a changed descriptor and never switches to a newer version on its own.

For cross-origin reads, allow the site origin to fetch the descriptor and all referenced files via CORS. Check [HTTP Range responses](/guides/share) on the data host. A query may still scan the entire table.

## Catalog features

See the [catalog reference](/reference/catalog) for metadata, SQL, downloads and error handling. To share a join with a local dependency, build the result as a table in the release.
