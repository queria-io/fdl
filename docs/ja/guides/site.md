---
title: プレビューを静的サイトとして出力する
---

`fdl export --site` で、[プレビューの画面](/ja/reference/catalog)を静的サイトに書き出せます。閲覧する人は FDL をインストールせずに、ブラウザーでテーブルを開いて SQL を実行できます。

## 手元で確認する

[ビルドしたプロジェクト](/ja/guides/create)の `coffee_shop/` で、現在のコミットを開きます。

```sh
fdl preview
```

表示された URL を開き、SQL エディターで次のクエリを実行します。

```sql
SELECT product, units, revenue
FROM main.sales
ORDER BY revenue DESC;
```

2 件の結果を確認したら、ターミナルで Ctrl+C を押してプレビューを終了します。

プレビューで使える[インストール済みのデータセット](/ja/guides/install)は、サイトには含まれません。別のデータセットと結合した結果を共有するには、事前にその結果をテーブルにしてビルドします。

## 画面とデータをまとめて出力する

確認したコミットにバージョンを付けます。すでに `1.0.0` を付けていれば、この手順は省けます。

```sh
fdl tag 1.0.0
```

ブラウザーで閲覧するだけなら、次のコマンドで画面とデータをまとめて出力します。

```sh
fdl export --site --tag 1.0.0
```

```text
site/
├── index.html
├── assets/
└── dataset/
    ├── datapackage.json
    ├── profiles/  # 統計を含む場合
    └── tables/
```

`fdl export` はタグで指定したコミットを使います。再ビルドやアップロードは行いません。`site/dataset/datapackage.json` の `version` は `1.0.0` になり、元の `dist/` は変わりません。

### ほかのプロジェクトからも取得できるようにする

サイトのデータを [`fdl install` で取得](/ja/guides/publish)できるようにするには、上の出力コマンドに `--base-url` を付けます。公開先の HTTPS URL を末尾の `/` まで指定します。

```sh
fdl export --site --tag 1.0.0 --base-url https://data.example.org/coffee_shop/1.0.0/
```

この例での取得先は `https://data.example.org/coffee_shop/1.0.0/dataset/datapackage.json` です。公開先を変える場合は、新しい URL で出力し直します。

## 配布済みのリリースを参照する

すでに[リリースを配布](/ja/guides/share)している場合は、画面だけを出力できます。`--tag` と `--base-url` は使わず、`--from` に特定のバージョンの `datapackage.json` を指定します。認証情報を含む URL や署名付き URL は使えません。

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

この場合、`site/` に `dataset/` は含まれません。ブラウザーは配布元から直接データを読むため、元のファイルを残してください。サイトは目録の URL とハッシュを記録し、目録が変わると読み込みを停止します。

## サイトを公開する

データを同梱する場合、ファイルを取得できる人は画面で非表示にした列も読めます。公開前に、データの再配布条件と公開先のアクセス権を確認します。

`site/` の中身だけを [GitHub Pages](/ja/integrations/github-pages) などで配信します。`--base-url` を指定した場合は、その URL に配置します。

サイトとデータの配信元が異なる場合は、目録と参照先の各ファイルをサイトから読めるように CORS を設定します。データの配信先で [HTTP Range の応答](/ja/guides/share)も確認してください。

公開した URL を開き、最初の SQL でプレビューと同じ 2 件が返ることを確認します。
