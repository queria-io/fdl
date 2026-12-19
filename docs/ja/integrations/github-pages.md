---
title: GitHub Pages
---

GitHub Pages でデータセットを公開すると、ブラウザーでテーブルを閲覧したり、`fdl install` で別のプロジェクトから取得したりできます。

ここでは GitHub のアカウント名を `example`、公開用リポジトリ名を `reports` とします。URL は自分の公開先に置き換えてください。

## 公開先に合わせてサイトを出力する

[静的サイトの出力ガイド](/ja/guides/site)でタグ `1.0.0` を付けた `coffee_shop/` で実行します。`--base-url` には、リポジトリ名とバージョンを含む公開先の HTTPS URL を末尾の `/` まで指定します。

```sh
fdl export --site --tag 1.0.0 --base-url https://example.github.io/reports/coffee_shop/1.0.0/
```

`fdl export` は手元に `site/` を作ります。GitHub へのアップロードは行いません。

## GitHub Pages で公開する

1. `reports` リポジトリの `docs/coffee_shop/1.0.0/` に、`site/` の中身をすべてコピーします。
2. `docs/` 直下に空の [`.nojekyll`](https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site) を置き、`index.html` から `coffee_shop/1.0.0/` にリンクします。
3. 公開してよいファイルだけが含まれていることを確認し、変更を GitHub の `main` ブランチに反映します。
4. リポジトリの [Settings → Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) で `Deploy from a branch` を選び、`main` と `/docs` を指定して保存します。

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
            ├── profiles/  # 統計を含む場合
            └── tables/
```

`docs/` が[サイトのルート](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages)です。URL の `/reports/` は GitHub Pages が付けるので、`docs/` の中に `reports/` は作りません。

## 公開したデータを確認する

配信が済んだら、`--base-url` に指定した URL を開き、`main.sales` の行を確認します。別のプロジェクトから取得するには、空のディレクトリで次のコマンドを実行します。

```sh
fdl install https://example.github.io/reports/coffee_shop/1.0.0/dataset/datapackage.json
```

必要に応じて、配信中の Parquet ファイルで[部分取得を確認](/ja/guides/share)します。

## 新しいバージョンを追加する

`1.0.1` を公開するときは、`--tag` と `--base-url` の両方を新しい版に合わせ、`docs/coffee_shop/1.0.1/` に出力結果を置きます。`docs/index.html` にリンクを追加し、旧版を使う人のために `1.0.0/` も残します。

全バージョンを含めると [GitHub Pages の容量や帯域幅の制限](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)を超える場合は、データを[オブジェクトストレージに配布](/ja/guides/share)し、GitHub Pages には閲覧画面だけを置けます。

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

この場合は配布元で [CORS を設定](/ja/guides/site)し、`fdl install` にも `--from` と同じ URL を使います。
