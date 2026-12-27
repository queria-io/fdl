---
title: GitHub Pages で公開する
description: GitHub Actions で公開のデータセットを毎日更新し、ほかのサービスを使わずに GitHub Pages から配信します。
---

公開のデータセットは、GitHub Pages で配信し、GitHub Actions で更新できます。このページのワークフローは、ファイルを毎日取り込み、変わっていれば新しいバージョンを公開します。公開したファイルは `site` ブランチが持ち、Pages はそのコピーを配信します。

先に[はじめての公開](/ja/getting-started)の手順でデータセットを作り、そのディレクトリを公開リポジトリに入れてください。

## サイトを公開先にする

`url` にはサイトのアドレス（`https://<owner>.github.io/<repository>/` など）、`store` にはチェックアウトの隣のフォルダを書きます。

```json
"fdl:publish": { "pages": { "url": "https://example.github.io/shop/", "store": "../site" } }
```

## リポジトリを準備する

Settings > Pages で、ソースに GitHub Actions を選びます。ブランチは最初に 1 度だけ作ります。

```sh
git switch --orphan site
git commit --allow-empty -m "Published files"
git push -u origin site
```

## ワークフローを追加する

`.github/workflows/publish.yml` を既定のブランチに追加します。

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
          gh release download cli-v2.0.0-alpha.8 -R queria-io/fdl -p fdl-x86_64-unknown-linux-gnu.tar.gz -p SHA256SUMS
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
            fdl push "$id"
            fdl publish "$id"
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

ファイルの列が変わったときは、手元のチェックアウトでも `fdl add` を実行し、`datapackage.json` をコミットしてください。このファイルが列の ID を持ちます。

## 読む

```sh
fdl url --sql --from https://example.github.io/shop/
```

出力された文を DuckDB で実行します。Pages は、すべてのファイルを 10 分間キャッシュすることをリーダーに許可します。そのため、新しいバージョンが読めるまで 10 分ほどかかることがあります。ブラウザのリーダーに必要な Range リクエストと、ほかのサイトのページからのリクエスト（CORS）も使えます。

この URL はブラウザでも開けます。`fdl publish` が[データセットのページ](/ja/guides/publishing#フォルダのページ)を書き出します。

## 制限

- [GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) のサイトは 1 GB までで、転送量の目安は月 100 GB です。GitHub の Git に入れられるファイルは 100 MB までです。`fdl expire` で古いバージョンのデータを削除するか、大きいデータセットは [S3 互換ストレージ](/ja/guides/publishing#s3-互換ストレージ)に公開してください
- バージョンは FDL が管理するので、ブランチのコミットは 1 つだけにします。`fdl expire` や `fdl withdraw` で削除したファイルは、ブランチからも消えます。ただし GitHub は、古いコミットの ID を知っている人には、そのコミットを返すことがあります。公開したままにできないデータは、GitHub Support に削除を依頼してください
