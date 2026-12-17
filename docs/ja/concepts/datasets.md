---
title: データセット
---

データセットは、関連する表とその説明を一つの名前でまとめたものです。例えば `coffee_shop` には、顧客、商品、注文、売上の 4 つの表があります。利用者はデータセットを一度インストールすれば、すべての表を SQL で参照できます。

特定のバージョンのデータセットを配布したものを[リリース](/ja/concepts/versioning)と呼びます。

## Data Package と datapackage.json

[Data Package 2.0](https://datapackage.org/standard/data-package/) は、データセットの内容や構成を記述するための規格です。FDL では、この規格に沿ってデータセット名、バージョン、表の一覧を `datapackage.json` に記録します。

例えば、`coffee_shop` の配布用ファイルを開くと、売上表 `main.sales` について次のことが分かります。

- [Data Resource](https://datapackage.org/standard/data-resource/) は、`resources` に並ぶ一つの項目を定義します。`name` が `main.sales` の項目を探すと、`path` からその表の Iceberg メタデータを開けます。
- [Table Schema](https://datapackage.org/standard/table-schema/) は、表の列や制約を記述する仕様です。売上表の `schema.fields` には、`product`、`units`、`revenue` の列名と型が並びます。

[開発用の `datapackage.json`](/ja/reference/project)でも同じ仕様を使います。例えば、入力が CSV の場合は [Table Dialect](https://datapackage.org/standard/table-dialect/) で区切り文字などを指定できます。ビルド後の表を読む人が CSV の設定を知る必要はありません。

## どちらの datapackage.json を編集する？

編集するのはプロジェクトのルートにあるファイルだけです。`fdl build` がその定義を読み、利用者向けにもう一つのファイルを生成します。

| 項目 | [開発用](/ja/reference/project) | [配布用（ローカルビルド）](/ja/spec/) |
| --- | --- | --- |
| 場所 | `datapackage.json` | `dist/datapackage.json` |
| 役割 | 表をどう作るか | 完成した表をどう開くか |
| サンプルの `resources` | 入力の CSV 3 件 | 完成した Iceberg の表 4 件 |
| 売上表 `main.sales` | `fdl:build` で `models/sales.sql` を指定 | 表の参照先として Iceberg のメタデータを指定 |
| 共有方法 | 定義とソースを Git で管理 | 目録と参照先のファイルを一緒に配布 |

データセット名、バージョン、説明は配布用にも引き継がれます。訂正するときは開発用の定義や元データを修正し、新しいバージョンをビルドします。

### 開発用の `datapackage.json`

[Getting Started](/ja/getting-started) の `coffee_shop` で、売上表 `main.sales` がどこに登場するかを見てみましょう。開発用の `resources` にあるのは、顧客、商品、注文の CSV 3 件です。売上表を作る SQL と出力する列は、次のように `fdl:build` に指定します。

```json
{
  "fdl:build": {
    "models": {
      "main.sales": {
        "path": "models/sales.sql",
        "schema": {"fields": [
          {"name": "product", "type": "string"},
          {"name": "units", "type": "integer"},
          {"name": "revenue", "type": "integer"}
        ]}
      }
    }
  }
}
```

ここでは売上表の定義だけを抜き出しています。[サンプルの全体と SQL](/ja/reference/project#sql-モデル)も確認できます。

### 配布用の `dist/datapackage.json`

`fdl build` が SQL を実行すると、売上表が 4 件目の表として `resources` に加わります。次はその 1 件だけを抜き出した例です。`hash` は例示用の値です。

```json
{
  "resources": [
    {
      "name": "main.sales",
      "type": "table",
      "format": "iceberg",
      "path": "tables/main/sales/metadata/00001.metadata.json",
      "schema": {"fields": [
        {"name": "product", "type": "string"},
        {"name": "units", "type": "integer"},
        {"name": "revenue", "type": "integer"}
      ]},
      "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
    }
  ]
}
```

列名と型は開発用の定義と同じです。`path` は完成した表の Iceberg メタデータを指します。利用者は `models/sales.sql` を実行せずに `main.sales` を開けます。

## SQL での表の名前

作成元のプロジェクトでは売上の表を `main.sales` と書きます。レポート用のプロジェクトで `cafe` という名前を付けて[データセットをインストール](/ja/guides/dependencies)すると、次のように 3 つの名前を並べて同じ表を参照できます。

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC
```

別名の `cafe` はレポート側で決めます。スキーマ名の `main` と表名の `sales` はデータセット側で定義します。この仕組みにより、[異なるデータセットの表を結合](/ja/guides/join)するときに、同名の表も区別できます。
