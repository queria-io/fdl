---
title: datapackage.json
---

ルートの `datapackage.json` は、[手書きでも生成でも](/ja/guides/metadata) 用意できます。[CSV から表を作る](/ja/guides/csv) で CSV を追加すると、次の内容になります。

```json
{
  "name": "places",
  "version": "1.0.0",
  "resources": [
    {
      "name": "main.places",
      "type": "table",
      "path": "data/places.csv",
      "format": "csv",
      "schema": {
        "fields": [
          {"name": "postal_code", "type": "string"},
          {"name": "town", "type": "string"}
        ]
      }
    }
  ]
}
```

`datapackage.json` と、依存先を固定した `datapackage.lock` をバージョン管理します。手元の `.fdl/` と生成物の `dist/`、`site/` は除外します。

## Table Schema と Data Package の関係

上の例を外側から順に見てみます。

- [Data Package](https://datapackage.org/standard/data-package/) はデータセット全体の定義です。名前、バージョン、リソースの一覧を記述します。
- `resources` の各要素が [Data Resource](https://datapackage.org/standard/data-resource/) です。この例では `main.places` の元になる CSV を指定しています。
- その中の `schema` が [Table Schema](https://datapackage.org/standard/table-schema/) です。表一つの構造を記述します。例では `fields` で `postal_code` を文字列に指定し、`0012345` の先頭のゼロを保持します。制約、主キー、外部キーも定義できます。

Table Schema は単独でも使えます。Data Resource の仕様では、この例のように直接書く方法と、別ファイルのパスや URL を指定する方法があります。なお、SQL でいうスキーマは `main.places` の `main` のように表をまとめる名前空間を指します。

## 名前とバージョン

データセット名、依存先の別名、スキーマ名、表名はそれぞれ `^[a-z_][a-z0-9_]*$` に従います。表の指定にはスキーマ名と表名が必要です。バージョンは `^[A-Za-z0-9][A-Za-z0-9._-]*$` に従い、完全一致で比較します。`1.0` と `1.0.0` は別の値です。

## 表

表ごとに `resources` に要素を追加します。`path` はこのファイルからの相対パスです。CSV の場合は `format` を `csv` とし、`schema.fields` に見出しの順で列を並べます。CSV は UTF-8 で、列名の重複は認めません。

| 型 | 値 |
| --- | --- |
| `string` | 空白と先頭のゼロを保持する UTF-8 文字列 |
| `integer` | 符号付き 64 ビット整数 |
| `number` | 64 ビット浮動小数点数 |
| `boolean` | 真偽値 |

引用符のない空欄は null、引用符で囲んだ空欄は空文字列です。変換エラーにはファイル、行、列が表示されます。該当する値か宣言した型を修正して再ビルドしてください。

## SQL モデル

[サンプル](/ja/getting-started) の `main.sales` は `type: table`、`format: sql`、`path: models/sales.sql` として登録します。`schema.fields` には `product`（string）、`units`（integer）、`revenue`（integer）をこの順で定義します。

`data/customers.csv`

```csv
customer_id,name
1,Alex
2,Sam
```

`data/products.csv`

```csv
product_id,product,price
1,Latte,5
2,Espresso,3
```

`data/orders.csv`

```csv
order_id,customer_id,product_id,quantity
1,1,1,2
2,2,2,4
3,2,1,1
```

`models/sales.sql`

```sql
SELECT p.product, SUM(o.quantity) AS units,
       SUM(o.quantity * p.price) AS revenue
FROM main.orders AS o
JOIN main.products AS p ON p.product_id = o.product_id
GROUP BY p.product
```

ビルド時に FDL はプロジェクト内の CSV の表を対象に、SQL ファイルごとに読み取り専用のクエリを一つ実行します。結果を宣言したスキーマと照合し、表として配布します。利用者に SQL ファイルや dbt は不要です。

## 表ごとのファイルの記述ルール

`SCHEMA.TABLE` に対して、プロジェクトのルートから次のどちらか一つを任意で追加できます。

- `SCHEMA/TABLE.fdl.yml` に YAML で記述します。
- `SCHEMA/TABLE.fdl.md` の冒頭に同じ YAML を frontmatter として記述します。残りの本文は配布物の `docs/SCHEMA/TABLE.md` に入ります。

`name: TABLE` で表名を指定します。任意項目の `title` と `description` は表の表示名と説明です。`columns` の各要素では既存の列を `name` で指定し、必要に応じて `title` と `description` を付けます。`schema.fields` の列順と型は維持します。

表や列が存在しない、表名が一致しない、キーや列指定が重複する、同じ表に両形式がある、ガイドの出力先が重複する場合はビルドに失敗します。JSON と YAML に同じ項目があっても、値が同じなら受け付けます。値が異なる場合は両方のパスと項目名を示して停止します。表ごとのファイルは FDL の作成用の拡張です。配布時は Data Package の標準項目に説明をまとめます。

## ビルド結果

`fdl build` はルートの定義を変更せず、ローカル出力の場合は [dist/datapackage.json](/ja/spec/) を生成します。データセット名、バージョン、説明、表名、列定義を引き継ぎ、各表の参照先を固定した Iceberg メタデータファイルに変更して、そのファイルのハッシュを記録します。生成した定義を修正する場合は、生成元を編集してから定義を作り直し、再ビルドします。
