---
title: DuckDB
---

[Getting Started](/ja/getting-started) でインストールしたデータセットは [`fdl duckdb`](/ja/reference/cli#fdl-duckdb) で開けます。ブラウザーで分析するときは `fdl duckdb --ui` を使います。

既存の DuckDB セッションに直接接続する場合は、FDL 拡張を使います。FDL CLI やプロジェクトの作成は不要です。

## 拡張を読み込む

使用する DuckDB のバージョンに合わせて[コミュニティ拡張](https://duckdb.org/docs/current/extensions/community_extensions)を一度インストールし、セッションごとに読み込みます。

```sql
INSTALL fdl FROM community;
LOAD fdl;
```

## 手元のリリースを開く

[データセットを作成する](/ja/guides/create) の `coffee_shop/` で `fdl publish ../releases/coffee_shop --tag 1.0.0` を実行します。同じディレクトリで DuckDB を起動し、[配布用の目録](/ja/spec/)を指定します。

```sql
ATTACH '../releases/coffee_shop/versions/1.0.0/datapackage.json' AS cafe (TYPE fdl);
SELECT product, units, revenue
FROM cafe.main.sales
ORDER BY revenue DESC;
```

Latte が 15 ドル、Espresso が 12 ドルの順に並びます。`cafe` は接続時に付けた別名、`main.sales` は配布元が定義したテーブル名です。SQL は DuckDB が実行します。接続したデータセットは読み取り専用です。

## 配布済みのデータセットを開く

接続方法を一つ選び、例の URL や公開者名を置き換えます。同じ別名を再利用する前に `DETACH cafe;` を実行します。どの接続先でも先ほどの SELECT を使えます。

HTTPS URL を直接指定するとレジストリを経由しません。[静的サイトに同梱](/ja/guides/site)した場合は `dataset/` 配下の目録を使います。

```sql
ATTACH 'https://example.org/coffee_shop/1.0.0/dataset/datapackage.json'
AS cafe (TYPE fdl);
```

レポートを再現するには[レジストリのリリース](/ja/spec/registry)をバージョンまで指定します。拡張の既定の接続先は queria.io です。別のサービスを使う場合は `REGISTRY` を指定します。

`example/coffee_shop@1.0.0` はレジストリの識別子です。ローカルの相対パスは `./` または `../` で始めます。SQL では `AS` で付けた別名を使います。

```sql
ATTACH 'example/coffee_shop@1.0.0' AS cafe (TYPE fdl);
```

```sql
ATTACH 'example/coffee_shop@1.0.0' AS cafe
(TYPE fdl, REGISTRY 'https://registry.example.org');
```

レジストリに既定のリリースがあれば、バージョンを省略できます。なければ指定が必要です。接続を解除するまでリリースは変わりません。

```sql
ATTACH 'example/coffee_shop' AS cafe (TYPE fdl);
```

## 接続とインストールの違い

`ATTACH` は一つのリリースを開きます。プロジェクトのロックファイルは変更せず、作業ディレクトリの別名も自動登録しません。ビルドをまたいで依存先を管理するには [`fdl install`](/ja/guides/dependencies) を使います。二つのリリースを直接結合するには、それぞれ別の名前で接続します。
