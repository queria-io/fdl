---
title: データセット
---

一つの FDL プロジェクトで管理するデータセットは一つです。複数のプロジェクトのリリースは[データカタログ](/ja/concepts/catalogs)にまとめて掲載できます。

データセットは、関連するテーブルとその説明を一つの名前で管理・配布する単位です。[Getting Started](/ja/getting-started) の `coffee_shop` には、顧客、商品、注文、売上の 4 つのテーブルがあります。

- テーブルは、行と列で構成されるデータのまとまりです。売上テーブル `main.sales` には商品ごとに 1 行あります。
- データは、商品名 `Latte` や販売数 `3` など、テーブルに記録する値です。
- コミットは、データセットの状態を ID 付きで保存したものです。
- [タグ](/ja/concepts/versioning)は、コミットに付けた名前です。例えば `1.0.0` です。

## Data Package と datapackage.json

FDL は [Data Package 2.0](https://datapackage.org/standard/data-package/) に沿って、データセット名やテーブルの一覧を `datapackage.json` に記録します。

配布用の `datapackage.json` で売上テーブル `main.sales` の保存場所と列の型を確認できます。

- `resources` の各項目（[Data Resource](https://datapackage.org/standard/data-resource/)）が一つのテーブルに対応します。`name` が `main.sales` の項目を探すと、`path` に Iceberg メタデータの場所が書かれています。
- `schema`（[Table Schema](https://datapackage.org/standard/table-schema/)）は列と制約を定義します。`schema.fields` で `product`、`units`、`revenue` の型を確認できます。

[開発用のファイル](/ja/reference/project)では、[Table Dialect](https://datapackage.org/standard/table-dialect/) で入力 CSV の区切り文字なども指定できます。この設定はビルド時にだけ使います。

## どちらの datapackage.json を編集する？

プロジェクト直下の `datapackage.json` を編集します。`fdl build` がこの定義からビルド結果の `dist/datapackage.json` を生成します。

| 項目 | [開発用](/ja/reference/project) | ビルド結果 |
| --- | --- | --- |
| 場所 | `datapackage.json` | `dist/datapackage.json` |
| 役割 | テーブルをどう作るか | 完成したテーブルをどう開くか |
| サンプルの `resources` | 入力の CSV 3 件 | 完成した Iceberg のテーブル 4 件 |
| 売上テーブル `main.sales` | `fdl:build` で `models/sales.sql` を指定 | `path` で Iceberg メタデータを指定 |
| 保存方法 | 定義とソースを Git で管理 | FDL がコミットとして保存 |

`dist/datapackage.json` に `version` は入りません。`fdl tag 1.0.0` でコミットに名前を付け、`fdl push ../releases/coffee_shop --tag 1.0.0` または `fdl export --site --tag 1.0.0` を実行すると、[配布用のファイル](/ja/spec/)に `"version": "1.0.0"` が入ります。

### 開発用の `datapackage.json`

`coffee_shop` の `resources` には顧客、商品、注文の CSV を指定します。売上テーブルを作る SQL と出力列は `fdl:build` に定義します。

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

[入力 CSV を含む定義と SQL の全文](/ja/reference/project#sql-モデル)

### ビルド後の `dist/datapackage.json`

`fdl build` が SQL を実行し、`resources` に売上テーブルを追加します。以下は売上テーブルの抜粋です。`hash` は例示用です。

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

`path` はビルド済みのテーブルの Iceberg メタデータを指します。利用者は SQL モデルを実行せずに、同じ列名と型で `main.sales` を開けます。

## SQL でのテーブル名

作成元では売上テーブルを `main.sales` と書きます。別のプロジェクトに `coffee_shop` を `cafe` という名前で[インストール](/ja/guides/dependencies)すると、テーブル名の前に `cafe.` を付けて参照できます。

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC
```

`cafe` は利用者が選ぶ別名です。スキーマ名 `main` とテーブル名 `sales` は作成者が決めます。[複数のデータセットを結合](/ja/guides/join)するときも、別名で同名のテーブルを区別できます。
