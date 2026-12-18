---
title: データセットを作成する
---

[Getting Started](/ja/getting-started) で使う `coffee_shop` を、サンプルの CSV から作ります。手元に [FDL](/ja/installation) があれば、公開データセットを取得せずに始められます。

## プロジェクトを作成する

`coffee_shop/` がないディレクトリで実行します。サンプルの CSV 4 件と設定ファイルが `coffee_shop/` に作られます。

```sh
fdl init --example
cd coffee_shop
```

## ビルドして公開前に確認する

[`fdl build`](/ja/concepts/storage) は 4 つの CSV をテーブルに変換し、検証したテーブルを一つのコミットとして手元に保存します。まだ外部には公開されません。

```sh
fdl build
fdl preview
```

表示された URL を開き、[カタログ](/ja/reference/catalog)で `main.sales` に `product`、`units`、`revenue` の 3 列があることを確認します。

確認したら、ターミナルで Ctrl+C を押してプレビューを終了します。

## 次のステップ

- [データセットを公開する](/ja/guides/publish)
- [自分の CSV からテーブルを作る](/ja/guides/csv)
- [テーブルや列に説明を付ける](/ja/guides/metadata)
