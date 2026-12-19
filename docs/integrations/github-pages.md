---
title: GitHub Pages
---

Host a dataset on GitHub Pages so readers can browse tables in a browser or use `fdl install` in another project.

This example uses the GitHub account `example` and a publishing repository named `reports`. Replace the URLs with your own.

## Export for the published URL

Run this in `coffee_shop/` after [tagging the sample as 1.0.0](/guides/site). Set `--base-url` to the full HTTPS URL, including the repository name, version and trailing slash.

```sh
fdl export --site --tag 1.0.0 --base-url https://example.github.io/reports/coffee_shop/1.0.0/
```

`fdl export` creates `site/` locally. It does not upload files to GitHub.

## Publish on GitHub Pages

1. Copy everything inside `site/` into `docs/coffee_shop/1.0.0/` in the `reports` repository.
2. Add an empty [`.nojekyll`](https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site) file in `docs/` and link to `coffee_shop/1.0.0/` from `docs/index.html`.
3. Check that the files are safe to publish, then commit the changes to the repository’s `main` branch on GitHub.
4. In [Settings → Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site), select `Deploy from a branch`, choose `main` and `/docs`, and save.

```text
reports/
└── docs/
    ├── .nojekyll
    ├── index.html
    └── coffee_shop/1.0.0/
        ├── index.html
        ├── assets/
        └── dataset/
            ├── datapackage.json
            ├── profiles/  # When profiles are included
            └── tables/
```

The [site root](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages) corresponds to `docs/`. GitHub Pages adds `/reports/` to the URL, so do not create another `reports/` directory inside `docs/`.

## Check the published dataset

Once deployed, open the URL you passed to `--base-url` and check the rows in `main.sales`. To install the release in another project, run this command in an empty directory.

```sh
fdl install https://example.github.io/reports/coffee_shop/1.0.0/dataset/datapackage.json
```

You can also [test byte range requests](/guides/share) on a hosted Parquet file.

## Add a version

To publish `1.0.1`, update both `--tag` and `--base-url` and place the exported files in `docs/coffee_shop/1.0.1/`. Add a link in `docs/index.html` and keep `1.0.0/` available to existing readers.

If hosting all versions would exceed [GitHub Pages size or bandwidth limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits), [publish the data to object storage](/guides/share) and host just the viewer on GitHub Pages.

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

In this case, [configure CORS](/guides/site) on the data host and use the same URL for `fdl install` and `--from`.
