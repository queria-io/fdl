---
title: Export the preview as a static site
---

Use `fdl export --site` to share the [preview interface](/reference/catalog) as a static site. Readers can browse tables and run SQL in their browser without installing FDL.

## Check the preview locally

Open the current commit in the [coffee_shop project you built](/guides/create). Run this command in `coffee_shop/`.

```sh
fdl preview
```

Open the printed URL and run this query in the SQL editor.

```sql
SELECT product, units, revenue
FROM main.sales
ORDER BY revenue DESC;
```

Check that the query returns two rows, then press Ctrl+C in the terminal to stop the preview.

[Installed datasets](/guides/install) are available in the local preview only. To share the result of a join with another dataset, build the result as a table in your release first.

## Bundle the viewer and data

Tag the commit you reviewed. Skip this step if it already has the tag `1.0.0`.

```sh
fdl tag 1.0.0
```

For browser access alone, bundle the viewer and data with this command.

```sh
fdl export --site --tag 1.0.0
```

```text
site/
├── index.html
├── assets/
└── dataset/
    ├── datapackage.json
    ├── profiles/  # When profiles are included
    └── tables/
```

`fdl export` uses the tagged commit without rebuilding or uploading it. It sets `version` to `1.0.0` in `site/dataset/datapackage.json` and leaves `dist/` unchanged.

### Allow installation from other projects

To let readers [use `fdl install`](/guides/publish), add `--base-url` to the export command above. Specify the site’s HTTPS URL with a trailing slash.

```sh
fdl export --site --tag 1.0.0 --base-url https://data.example.org/coffee_shop/1.0.0/
```

In this example, readers install from `https://data.example.org/coffee_shop/1.0.0/dataset/datapackage.json`. If you move the site, export it again with the new URL.

## Reuse a published release

If you’ve already [published a release](/guides/share), you can export just the viewer. Omit `--tag` and `--base-url` and pass the version-specific HTTPS URL of `datapackage.json` to `--from`. Signed URLs and URLs containing credentials are rejected.

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

This export omits `dataset/` from `site/`. Keep the original files available so readers’ browsers can fetch them directly. The site records the descriptor URL and hash and stops loading the release if the descriptor changes.

## Publish the site

Anyone who can download the bundled files can read columns hidden in the viewer. Check redistribution rights and access settings before publishing.

Deploy only the contents of `site/` to a host such as [GitHub Pages](/integrations/github-pages). If you specified `--base-url`, deploy to that URL.

For cross-origin reads, allow the site to fetch the descriptor and all referenced files via CORS. Check [HTTP Range responses](/guides/share) on the data host.

Open the published URL and run the first query again. It should return the same two rows as the preview.
