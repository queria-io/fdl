---
title: プレビューを静的サイトとして出力する
---

`fdl preview` と同じ画面とデータを静的サイトで配信できます。URL を開くと、利用者は FDL をインストールせずにブラウザーでテーブルを閲覧し、SQL を実行できます。

## 手元で画面を確認する

[Getting Started](/ja/getting-started) でビルドした `coffee_shop/` で、現在のコミットを確認します。

```sh
fdl preview
```

表示された URL を開き、`main.sales` を選んで列とデータの先頭行を確認します。SQL エディターで次のクエリを実行します。

```sql
SELECT product, units, revenue FROM main.sales ORDER BY revenue DESC
```

サンプルでは Latte と Espresso が返ります。ターミナルで Ctrl+C を押してプレビューを終了します。

## 画面とデータをまとめて出力する

確認したコミットにまだタグがなければ、`fdl tag 1.0.0` を実行します。出力時にタグを指定すると、`site/dataset/datapackage.json` の `version` にその値が入ります。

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

`site/` の中身をすべて HTTP または HTTPS で配信します。ページを開き、プレビューを停止したまま同じ SQL で 2 件が返ることを確認します。相対パスで参照するため、`/coffee_shop/1.0.0/` のようなサブディレクトリにも配置できます。

出力には画面、[FDL.js と Icebird](/ja/reference/catalog)、ローカルのリリース一式が含まれます。ファイルを取得できる人は、画面で非表示にした列も含めて全データをダウンロードできます。共有前に再配布の条件とアクセス権を確認してください。コマンドを実行しただけでは外部に公開されません。

別のプロジェクトから同梱のデータセットを HTTPS で利用するには、出力時に `--base-url` を指定します。タグを付けたデータセットを[レジストリに公開](/ja/guides/registry)することもできます。

## 配布済みのリリースを参照する

データが大きいときは、先に[リリースを配布](/ja/guides/share)します。次の URL を、バージョンを固定した目録の URL に置き換えます。

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

`dataset/` を同梱せず、サイトに目録の URL とハッシュを記録します。目録が変わると読み込みを停止し、新しいバージョンには自動で切り替わりません。元のリリースのファイルは残してください。

サイトとデータの配信元が異なる場合は、目録と参照先の各ファイルについて、サイトからの読み取りを CORS で許可します。データの配信先で [HTTP Range の応答](/ja/guides/share)も確認してください。SQL によってはテーブル全体の読み込みが必要です。

## カタログの機能

[カタログの機能仕様](/ja/reference/catalog)で、表示項目、SQL、ダウンロード、エラー時の動作を確認できます。手元の依存先との結合結果を共有するには、結果をテーブルとしてビルドしてリリースに含めます。
