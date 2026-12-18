---
title: データセット
---

データセットごとに独立したプロジェクトを作ります。複数のプロジェクトのリリースは[データカタログ](/ja/concepts/catalogs)にまとめて掲載できます。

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
| サンプルの `resources` | 入力の CSV 4 件 | 完成した Iceberg のテーブル 4 件 |
| 売上テーブル `main.sales` | `data/sales.csv` | Iceberg メタデータ |
| 保存方法 | 定義とソースを Git で管理 | FDL がコミットとして保存 |

`dist/datapackage.json` に `version` は入りません。`fdl tag 1.0.0` でコミットに名前を付け、`fdl publish ../releases/coffee_shop --tag 1.0.0` または `fdl export --site --tag 1.0.0` を実行すると、[配布用のファイル](/ja/spec/)に `"version": "1.0.0"` が入ります。

### 開発用の `datapackage.json`

`coffee_shop` の `resources` には顧客、商品、注文、売上の CSV を指定します。以下は売上テーブルの抜粋です。

```json
{
  "resources": [
    {
      "name": "main.sales",
      "type": "table",
      "format": "csv",
      "path": "data/sales.csv",
      "schema": {"fields": [
        {"name": "product", "type": "string"},
        {"name": "units", "type": "integer"},
        {"name": "revenue", "type": "integer"}
      ]}
    }
  ]
}
```

### ビルド後の `dist/datapackage.json`

ビルド後の `resources` から同じテーブルを抜粋します。`hash` は例示用です。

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

列名と型は開発用と同じです。`path` はビルド済みのテーブルの Iceberg メタデータを指します。

## SQL でのテーブル名

作成元では売上テーブルを `main.sales` と書きます。別のプロジェクトに `coffee_shop` を `cafe` という名前で[インストール](/ja/guides/dependencies)すると、テーブル名の前に `cafe.` を付けて参照できます。

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC
```

`cafe` は利用者が選ぶ別名です。スキーマ名 `main` とテーブル名 `sales` は作成者が決めます。[複数のデータセットを結合](/ja/guides/join)するときも、別名で同名のテーブルを区別できます。
