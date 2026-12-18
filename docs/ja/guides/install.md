---
title: データセットを取得する
---

`fdl install` は、今いるディレクトリにデータセットを追加します。`fdl init` は不要です。

## 取得先を指定する

`example/coffee_shop` の `example` は公開者のハンドル、`coffee_shop` はデータセット名です。

```sh
fdl install example/coffee_shop
```

手元のファイルを指定するときは、`./example/coffee_shop/datapackage.json` のように相対パスの先頭に `./` または `../` を付けます。

## バージョンを指定する

[queria.io](/ja/integrations/queria) から特定のバージョンを取得するには、データセット名の末尾に `@バージョン` を付けます。

```sh
fdl install example/coffee_shop@1.0.0
```

バージョンを省略すると、初回は公開者が指定した既定のバージョンを取得します。配布用の `datapackage.json` の HTTPS URL やローカルパスも指定できます。

## 別名を付ける

同名のデータセットを区別するには、`--as` で別名を付けます。次の例は別の空のディレクトリで試してください。

```sh
fdl install example/coffee_shop@1.0.0 --as cafe
fdl duckdb --ui
```

SQL ではデータセット名の代わりに `cafe` を使います。

```sql
SELECT * FROM cafe.main.sales
```

FDL は選んだバージョンと参照先を [datapackage.lock](/ja/spec/lock) に記録します。[依存先を更新](/ja/guides/dependencies)するまで同じバージョンを使えます。
