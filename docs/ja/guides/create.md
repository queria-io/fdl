---
title: データセットを作成する
---

[Getting Started](/ja/getting-started) で使った `coffee_shop` を、[FDL](/ja/installation) に付属の CSV から作ります。自分のファイルを使う場合は、[CSV からテーブルを作る](/ja/guides/csv)をご覧ください。

## サンプルプロジェクトを作る

`coffee_shop` という名前のファイルやディレクトリがない場所で実行します。

```sh
fdl init --example
cd coffee_shop
```

`data/` には顧客、商品、注文、売上の CSV が入っています。4 ファイルとも [datapackage.json](/ja/concepts/datasets) の `resources` に登録済みなので、`fdl add` は不要です。

`data/sales.csv` には、商品ごとに集計した販売数と売上が入っています。このファイルを `main.sales` として読み込みます。

## ビルドする

```sh
fdl build
```

FDL は 4 つの CSV を読み込み、列名と型を検証します。成功すると、4 つのテーブルを一つの[コミット](/ja/concepts/storage)として手元に保存し、コミット ID を表示します。

入力ファイルの一覧は `datapackage.json` に残ります。ビルドしたテーブルの一覧は `dist/datapackage.json` で確認できます。この時点ではまだ公開されていません。

## プレビューで売上を確認する

```sh
fdl preview
```

表示された URL をブラウザーで開き、[カタログ](/ja/reference/catalog)の SQL エディターで次のクエリを実行します。自分でビルドしたテーブルは、データセット名を付けずに `main.sales` と書けます。

```sql
SELECT product, units, revenue
FROM main.sales
ORDER BY revenue DESC;
```

| product | units | revenue |
| --- | ---: | ---: |
| Latte | 3 | 15 |
| Espresso | 4 | 12 |

ターミナルで Ctrl+C を押してプレビューを終了します。CSV を編集した場合は、もう一度 `fdl build` を実行してからプレビューを開きます。

## 次のステップ

- [テーブルや列に説明を付ける](/ja/guides/metadata)
- [データセットを公開する](/ja/guides/publish)
