---
title: プレビューを静的サイトとして出力する
---

URL を共有すると、利用者は FDL をインストールせずに表を閲覧し、SQL を実行できます。画面は `fdl preview` と同じです。静的サイトの配信先から画面とデータを読み込み、利用者のブラウザーで SQL を実行します。

## 手元で画面を確認する

[Getting Started](/ja/getting-started) で作った `coffee_shop/` で次のコマンドを実行します。

```sh
fdl build
fdl preview
```

表示された URL を開き、`main.sales` を選んで列とデータの先頭行を確認します。SQL エディターで次のクエリを実行します。

```sql
SELECT product, units, revenue FROM main.sales ORDER BY revenue DESC
```

バージョン `1.0.0` では Latte と Espresso が返ります。ターミナルで Ctrl+C を押してプレビューを終了します。

## 画面とデータをまとめて出力する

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

`site/` の中身をすべて HTTP または HTTPS で配信します。ページを開き、プレビューを停止したまま同じ SQL で 2 件が返ることを確認します。相対パスで参照するため、`/coffee_shop/1.0.0/` のようなサブディレクトリにも配置できます。

出力には画面、[FDL.js と Icebird](/ja/reference/catalog)、ローカルのリリース一式が含まれます。ファイルを取得できる人は、画面で非表示にした列も含めて全データをダウンロードできます。共有前に再配布の条件とアクセス権を確認してください。コマンドを実行しただけでは外部に公開されません。

別のプロジェクトから同梱のデータセットを HTTPS で利用するには、出力時に `--base-url` を指定します。[公開したデータセットをレジストリに登録する](/ja/guides/registry)。

## 配布済みのリリースを参照する

データが大きいときは、先に[リリースを配布](/ja/guides/share)します。次の URL を、バージョンを固定した目録の URL に置き換えます。

```sh
fdl export --site --from https://data.example.org/coffee_shop/1.0.0/datapackage.json
```

この場合、`dataset/` の同梱を省き、目録の URL とハッシュをサイトに記録します。利用者が元のリリースにアクセスできるように、参照先のファイルを保持してください。目録の内容が変わると読み込みを停止します。新しいバージョンに自動で切り替わることはありません。

サイトとデータの配信元が異なる場合は、目録と参照先の各ファイルについて、サイトからの読み取りを CORS で許可します。データの配信先で [HTTP Range の応答](/ja/guides/share)も確認してください。SQL によっては表全体の読み込みが必要です。

## カタログの機能

[カタログの機能仕様](/ja/reference/catalog)で、表示項目、SQL、ダウンロード、エラー時の動作を確認できます。手元の依存先との結合結果を共有するには、結果を表としてビルドしてリリースに含めます。
