---
title: queria.io
---

queria.io は FDL の既定の[レジストリ](/ja/concepts/registries)です。カタログで見つけたデータセットを、公開者名とデータセット名で取得できます。

## データセットを取得する

[Getting Started](/ja/getting-started) のサンプルを使います。空のディレクトリで実行してください。

```sh
fdl install example/coffee_shop
fdl duckdb --ui
```

`example` は公開者名、`coffee_shop` はデータセット名です。DuckDB UI では `coffee_shop.main.sales` で売上テーブルを参照できます。

バージョンを省略すると、公開者が指定した既定の版を取得します。既定の版がない場合や、特定の版を使いたい場合は `example/coffee_shop@1.0.0` のように指定します。

## queria.io にデータを預ける

[データセットにタグを付けた](/ja/guides/publish)ら、公開権限のあるアカウントで認証します。以下の `example` は自分の公開者名に置き換えてください。

`coffee_shop/` で[接続先](/ja/reference/configuration)を確認します。

```sh
fdl config get example:registry
```

`https://queria.io` と表示されたら、タグを指定して公開します。

```sh
fdl publish example/coffee_shop --tag 1.0.0
```

queria.io がリリースを保存し、カタログに掲載します。`pending` とコミット ID が返った場合は[レビュー待ち](/ja/guides/registry)です。承認後、配信が済むと利用者が取得できます。

データを訂正したら、新しいバージョンを公開します。公開済みの `1.0.0` はそのまま残ります。

```sh
fdl build
fdl tag 1.0.1
fdl publish example/coffee_shop --tag 1.0.1
```

## 自分のサイトにデータを置いたまま登録する

公開先の HTTPS URL を `--base-url` に指定して[静的サイトを出力・配信](/ja/guides/site)した場合は、queria.io の画面で公開者を選び、バージョンごとの `datapackage.json` の固定 HTTPS URL を登録します。

```text
https://data.example.org/coffee_shop/1.0.0/dataset/datapackage.json
```

サイトのトップページや `latest` は指定できません。queria.io は公開者と配信元の管理権限を確認し、リリースを検証して URL とハッシュを記録します。

データは引き続き自分のサイトから配信します。掲載の審査中も元のサイトの公開範囲は変わりません。登録したファイルは上書きせず、新しい版は別の URL で登録します。

## 取得したデータセットを更新する

新版が公開されても、利用中のプロジェクトは [datapackage.lock](/ja/spec/lock) に記録した版を使い続けます。更新するときは、データセットを取得したディレクトリで実行します。

バージョンを省略して取得した場合は、次のコマンドで公開者が指定した既定の版に更新できます。

```sh
fdl update coffee_shop
```

`@1.0.0` のように版を指定して取得した場合は、通常の更新対象から外れます。`1.0.1` に切り替えて固定するには、`--from` で指定します。

```sh
fdl update coffee_shop --from example/coffee_shop@1.0.1
```

[`--as` で別名を付けた場合](/ja/guides/dependencies)は、`fdl update` の直後にその別名を指定します。

## ほかのレジストリのデータを取得する

queria.io は管理者が許可した FDL 互換レジストリから[メタデータを定期的に収集](/ja/spec/registry)し、検索結果に公開元を表示します。データ本体は公開元にあります。

検索結果に表示された公開元の URL を `--registry` に指定します。

```sh
fdl install example/coffee_shop@1.0.0 --registry https://registry.example.org
```
