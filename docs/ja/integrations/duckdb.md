---
title: DuckDB
---

[インストールしたデータセット](/ja/guides/install)は `fdl duckdb` で開けます。すでに DuckDB を使っている場合は、[FDL 拡張で直接接続](#fdl-拡張で直接接続する)することもできます。

## インストールしたデータセットを開く

[Getting Started](/ja/getting-started) で `coffee_shop` を取得したディレクトリで実行します。初めて試す場合は、空のディレクトリで先に `fdl install example/coffee_shop` を実行してください。

```sh
fdl duckdb
```

DuckDB の対話シェルが開きます。FDL は [datapackage.lock](/ja/spec/lock) に記録したバージョンを読み取り専用で接続します。そのまま次の SQL を実行できます。

```sql
SELECT product, units, revenue
FROM coffee_shop.main.sales
ORDER BY revenue DESC;
```

`coffee_shop` はプロジェクトで使うデータセット名、`main.sales` はテーブル名です。[別名](/ja/guides/install)を `--as cafe` で指定した場合は `cafe.main.sales` と書きます。

### ブラウザーで操作する

対話シェルの代わりに DuckDB UI を使う場合は、ターミナルで次のコマンドを実行します。

```sh
fdl duckdb --ui
```

ブラウザーに入力した SQL は手元の DuckDB が実行します。接続先は対話シェルと同じです。UI の読み込みにはネットワーク接続が必要な場合があります。終了するにはターミナルで Ctrl+C を押します。

自分でビルドしたコミットの内容を確認するには [`fdl preview`](/ja/reference/cli#fdl-preview) を使います。

## FDL 拡張で直接接続する

FDL 拡張をインストール済みの DuckDB では、FDL CLI やプロジェクトがなくてもリリースを開けます。セッションごとに拡張を読み込みます。

```sql
LOAD fdl;
```

### レジストリから開く

[queria.io](/ja/integrations/queria) のリリースを `cafe` という別名で接続します。

```sql
ATTACH 'example/coffee_shop@1.0.0' AS cafe (TYPE fdl);

SELECT product, units, revenue
FROM cafe.main.sales
ORDER BY revenue DESC;
```

`ATTACH` は読み取り専用で接続し、`datapackage.lock` を読み書きしません。`@1.0.0` を省略すると、接続時にレジストリの既定の版を選びます。既定の版がない場合はバージョンを指定してください。

接続を解除するまで同じ版を使います。以下の例で `cafe` を再利用する前に、接続を解除してください。

```sql
DETACH cafe;
```

拡張は [CLI の接続先設定](/ja/reference/configuration)を読みません。別のレジストリを使う場合は `REGISTRY` を指定します。

```sql
ATTACH 'example/coffee_shop@1.0.0' AS cafe
(TYPE fdl, REGISTRY 'https://registry.example.org');
```

### URL またはローカルパスで開く

配布用の `datapackage.json` を直接指定する場合は、レジストリを経由しません。`REGISTRY` は併用できません。

公開先の HTTPS URL を `--base-url` に指定して[静的サイトを出力した場合](/ja/guides/site)は、そのサイトの `dataset/datapackage.json` を指定します。URL は実際の配信先に置き換えます。

```sql
ATTACH 'https://data.example.org/coffee_shop/1.0.0/dataset/datapackage.json'
AS cafe (TYPE fdl);
```

手元のリリースを開く場合は、絶対パスか `./` または `../` で始まる相対パスを指定します。例えば、[ビルド済みのプロジェクト](/ja/guides/create)の `coffee_shop/` で次のように[リリースを保存](/ja/guides/share)します。すでに `1.0.0` を付けていれば 1 行目は省きます。

```sh
fdl tag 1.0.0
fdl publish ../releases/coffee_shop --tag 1.0.0
```

同じディレクトリで DuckDB を起動し、`LOAD fdl;` の後に実行します。

```sql
ATTACH '../releases/coffee_shop/versions/1.0.0/datapackage.json' AS cafe (TYPE fdl);
```
