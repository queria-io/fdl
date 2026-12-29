---
title: Publish on GitHub Pages
description: Update a public dataset every day with GitHub Actions and serve it from GitHub Pages, without any other service.
---

GitHub Pages can serve a public dataset, and GitHub Actions can update it. The workflow on this page imports a file every day and publishes a new version if it changed. The branch `site` holds the published files, and Pages serves a copy of it.

Keep the dataset directory at the root of a public repository. For the example from [Getting started](/getting-started), use a copy of `shop` and put `sales.csv` in it. Keep the original directory for the local examples.

## Name the site as the host

Replace `fdl:publish` in `datapackage.json`. Set `url` to the address of the site, such as `https://<owner>.github.io/<repository>/`, and `store` to a folder beside the checkout:

```json
"fdl:publish": { "pages": { "url": "https://example.github.io/shop/", "store": "../site" } }
```

## Prepare the repository

Commit `sales.csv`, `datapackage.json`, `README.md`, `.gitignore` and the table descriptions to the default branch and push it. Start with a clean working tree.

Under Settings > Pages, select GitHub Actions as the source. Create the branch once:

```sh
default_branch=$(git branch --show-current)
git switch --orphan site
git commit --allow-empty -m "Published files"
git push -u origin site
git switch "$default_branch"
```

## Add the workflow

Save this as `.github/workflows/publish.yml`, commit it to the default branch and push it. Run Publish manually from Actions for the first publication. To fetch a new file every day, add a download step before `fdl add`.

```yaml
name: Publish
on:
  schedule: [{ cron: "0 3 * * *" }]
  workflow_dispatch:
permissions:
  contents: write
  pages: write
  id-token: write
concurrency: publish
jobs:
  publish:
    runs-on: ubuntu-latest
    environment:
      name: github-pages
      url: ${{ steps.deploy.outputs.page_url }}
    steps:
      - uses: actions/checkout@v5
        with: { path: source }
      - uses: actions/checkout@v5
        with: { path: site, ref: site }
      - name: Install fdl
        run: |
          gh release download cli-v2.0.0-alpha.9 -R queria-io/fdl -p fdl-x86_64-unknown-linux-gnu.tar.gz -p SHA256SUMS
          sha256sum --ignore-missing -c SHA256SUMS
          sudo tar -xzf fdl-x86_64-unknown-linux-gnu.tar.gz -C /usr/local/bin
        env:
          GH_TOKEN: ${{ github.token }}
      - name: Publish a version if the data changed
        working-directory: source
        env:
          FDL_AUTHOR_NAME: ${{ github.repository_owner }}
        run: |
          # Get the data here, for example with curl.
          fdl add sales.csv
          id=$(fdl commit --to pages)
          if [ "$id" != "nothing to commit" ]; then
            fdl push --to pages "$id"
            fdl publish --to pages "$id"
          fi
      - name: Save the published files
        working-directory: site
        run: |
          git add -A
          git -c user.name=github-actions -c user.email=github-actions@users.noreply.github.com \
            commit --amend --allow-empty -m "Published files"
          git push --force-with-lease origin site
      - uses: actions/upload-pages-artifact@v4
        with: { path: site }
      - id: deploy
        uses: actions/deploy-pages@v5
```

If the columns of the file change, run `fdl add` in your own checkout too and commit `datapackage.json`. It holds the IDs of the columns.

## Read it

```sh
fdl url --sql --from https://example.github.io/shop/
```

In DuckDB, run `INSTALL iceberg; LOAD iceberg;` and then the printed statement. Pages lets readers cache every file for 10 minutes, so a new version can take that long to appear. Pages also allows Range requests and requests from web pages of other sites (CORS), which readers in a browser need.

The URL also opens in a browser: `fdl publish` writes [a page about the dataset](/guides/publishing#the-page-of-a-folder) there.

## Limits

- [GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) serves sites of up to 1 GB, with a soft limit of 100 GB of traffic a month. Git on GitHub takes files of up to 100 MB. Delete the data of old versions with `fdl expire`, or publish larger datasets to [S3-compatible storage](/guides/publishing#s3-compatible-storage)
- The branch keeps a single commit, since FDL has its own versions. Files that `fdl expire` or `fdl withdraw` deletes therefore leave the branch too. GitHub can still serve an old commit to those who know its ID: ask GitHub Support to remove data that must not stay public
