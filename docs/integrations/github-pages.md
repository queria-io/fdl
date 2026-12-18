---
title: GitHub Pages
---

Use GitHub Pages for a small public site. Check the [site size and bandwidth limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) against the viewer and all releases you intend to keep.

## Publish under a project path

After tagging the [coffee shop example](/guides/site) as `1.0.0`, replace the example host and repository path with your own.

```sh
fdl export --site --tag 1.0.0 --base-url https://example.github.io/reports/coffee_shop/1.0.0/
```

Copy the contents of `site/` into `coffee_shop/1.0.0/` under the Pages artifact root. The repository path `reports/` is already in the site URL. Keep earlier releases in the same [deployment artifact](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages).

Open the published page. Check that `dataset/datapackage.json` under that URL returns JSON and [test a byte range](/guides/share) on a referenced data file. If the dataset outgrows Pages, export the viewer with `--from` and keep the data on object storage.
