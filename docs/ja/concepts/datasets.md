---
title: データセット
---

データセットは、関連するテーブルとその説明を一つの名前にまとめたものです。[Getting Started](/ja/getting-started) で取得した `coffee_shop` には、顧客、商品、注文、売上の 4 つのテーブルがあります。売上テーブル `main.sales` の 1 行は、1 商品の販売数と売上を表します。

一つのプロジェクトで一つのデータセットを管理します。[レジストリ](/ja/concepts/registries)に公開すると、そのレジストリの[カタログ](/ja/concepts/catalogs)に掲載されます。

## どの datapackage.json を編集する？

編集するのはプロジェクト直下の[開発用ファイル](/ja/reference/project)だけです。FDL は開発から配布まで、[Data Package 2.0](https://datapackage.org/standard/data-package/) に沿ってデータセットの内容を記述します。

| 段階 | ファイルの内容 | `version` |
| --- | --- | --- |
| 開発用 | `datapackage.json` に入力ファイルと列を指定します。 | 省略 |
| ビルド結果 | `dist/datapackage.json` は直近のコミットの Iceberg テーブルを指します。 | なし |
| 配布用 | 配布先の `datapackage.json` はタグで選んだコミットのテーブルを指します。 | タグ名 |

[`fdl build`](/ja/concepts/storage) で手元にコミットを保存し、[`fdl tag 1.0.0`](/ja/concepts/versioning) でそのコミットに名前を付けます。このタグを指定して `fdl publish` または `fdl export --site` を実行すると、配布用ファイルに `"version": "1.0.0"` が入ります。

## 開発用と配布用の例

`resources` の各項目（[Data Resource](https://datapackage.org/standard/data-resource/)）が一つのテーブルに対応し、`schema.fields`（[Table Schema](https://datapackage.org/standard/table-schema/)）に列名と型が並びます。どちらの例も、4 つのテーブルのうち `main.sales` だけを抜粋しています。

### 開発用

[データセットを作成する](/ja/guides/create)で使う `data/sales.csv` には、商品ごとの集計結果が入っています。`path` には開発用ファイルからの相対パスを指定します。

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "coffee_shop",
  "title": "Coffee Shop",
  "resources": [
    {
      "name": "main.sales",
      "type": "table",
      "format": "csv",
      "path": "data/sales.csv",
      "schema": {
        "fields": [
          {"name": "product", "type": "string"},
          {"name": "units", "type": "integer"},
          {"name": "revenue", "type": "integer"}
        ]
      }
    }
  ]
}
```

### 配布用

[サンプルの配布用ファイル](/examples/coffee_shop/1.0.0/datapackage.json)でもテーブル名と列は同じです。`path` は Iceberg メタデータのファイルを指します。`hash` と `bytes` はこのファイルのハッシュとバイト数です。

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "coffee_shop",
  "title": "Coffee Shop",
  "version": "1.0.0",
  "resources": [
    {
      "name": "main.sales",
      "type": "table",
      "format": "iceberg",
      "path": "tables/main/sales/metadata/00001.metadata.json",
      "hash": "sha256:595875cf946d049a23deeacbf91694263d15a634d969d291f571dd6531058501",
      "bytes": 1244,
      "schema": {
        "fields": [
          {"name": "product", "type": "string"},
          {"name": "units", "type": "integer"},
          {"name": "revenue", "type": "integer"}
        ]
      }
    }
  ]
}
```

CSV の[区切り文字などの設定](https://datapackage.org/standard/table-dialect/)や `fdl:scripts` のコマンドは[配布用ファイル](/ja/spec/)に含まれません。

## SQL でのテーブル名

`fdl install example/coffee_shop` で取得すると、`main.sales` の先頭にデータセット名を付けて参照できます。

```sql
SELECT * FROM coffee_shop.main.sales
```

[`--as cafe` で別名を付けた場合](/ja/guides/install)は、`cafe.main.sales` と書きます。別名と取得したバージョンは手元の [datapackage.lock](/ja/spec/lock) に記録されます。配布用ファイルのテーブル名は `main.sales` のままです。
