---
title: datapackage.json
---

テーブルを作るデータセットと、リリースを一覧にする[カタログ](#カタログの定義)は、別々のプロジェクトで管理します。どちらもルートに `datapackage.json` を置きます。

[開発用の定義](/ja/concepts/datasets)には Data Package 2.0 の標準項目を使います。ビルド手順などの [FDL 独自の拡張項目](https://datapackage.org/standard/glossary/) にだけ `fdl:` を付けます。`fdl.yml` は不要です。

ルートの `datapackage.json` は、[手書きでも生成でも](/ja/guides/metadata) 用意できます。[CSV からテーブルを作る](/ja/guides/csv) で CSV を追加すると、次の内容になります。

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "places",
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

上の例では、次の 3 つの仕様を使っています。

- [Data Package](https://datapackage.org/standard/data-package/) はデータセット全体の定義です。名前やリソースの一覧を記述します。
- `resources` の各要素が [Data Resource](https://datapackage.org/standard/data-resource/) です。この例では `main.places` の元になる CSV を指定しています。
- その中の `schema` が [Table Schema](https://datapackage.org/standard/table-schema/) です。一つのテーブルの構造を記述します。例では `fields` で `postal_code` を文字列に指定し、`0012345` の先頭のゼロを保持します。制約、主キー、外部キーも定義できます。

Table Schema は単独でも使えます。Data Resource の仕様では、この例のように直接書く方法と、別ファイルのパスや URL を指定する方法があります。なお、SQL でいうスキーマは `main.places` の `main` のようにテーブルをまとめる名前空間を指します。

## 名前とバージョン

データセット名、依存先の別名、スキーマ名、テーブル名はそれぞれ `^[a-z_][a-z0-9_]*$` に従います。テーブルの指定にはスキーマ名とテーブル名が必要です。

開発用の `version` は省略します。既存の値も配布時のバージョンには使いません。[`fdl tag`](/ja/concepts/versioning) でコミットにバージョンを付けます。タグは `^[A-Za-z0-9][A-Za-z0-9._-]*$` に従い、完全一致で比較します。`1.0` と `1.0.0` は別の値です。

## テーブル

入力 CSV ごとに `resources` に要素を追加します。`path` はこのファイルからの相対パスです。CSV の場合は `format` を `csv` とし、`schema.fields` に見出しの順で列を並べます。CSV は UTF-8 で、列名の重複は認めません。

区切り文字（`delimiter`）など、CSV の読み取り設定は [Table Dialect](https://datapackage.org/standard/table-dialect/) に従って `dialect` に記述します。入力 CSV だけに適用します。

| 型 | 値 |
| --- | --- |
| `string` | 空白と先頭のゼロを保持する UTF-8 文字列 |
| `integer` | 符号付き 64 ビット整数 |
| `number` | 64 ビット浮動小数点数 |
| `boolean` | 真偽値 |

引用符のない空欄は null、引用符で囲んだ空欄は空文字列です。変換エラーにはファイル、行、列が表示されます。該当する値か宣言した型を修正して再ビルドしてください。

## SQL モデル

[サンプル](/ja/getting-started) の `resources` には入力のテーブルを 3 件登録します。4 番目のテーブルを作る SQL は `fdl:build` の `models` に記述します。出力するテーブル名をキーに、プロジェクトからの相対パスと結果の Table Schema を指定します。入力と出力を通してテーブル名の重複は認めません。

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "coffee_shop",
  "resources": [
    {
      "name": "main.customers", "type": "table", "format": "csv",
      "path": "data/customers.csv",
      "schema": {"fields": [
        {"name": "customer_id", "type": "integer"},
        {"name": "name", "type": "string"}
      ]}
    },
    {
      "name": "main.products", "type": "table", "format": "csv",
      "path": "data/products.csv",
      "schema": {"fields": [
        {"name": "product_id", "type": "integer"},
        {"name": "product", "type": "string"},
        {"name": "price", "type": "integer"}
      ]}
    },
    {
      "name": "main.orders", "type": "table", "format": "csv",
      "path": "data/orders.csv",
      "schema": {"fields": [
        {"name": "order_id", "type": "integer"},
        {"name": "customer_id", "type": "integer"},
        {"name": "product_id", "type": "integer"},
        {"name": "quantity", "type": "integer"}
      ]}
    }
  ],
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

ビルド時に FDL はプロジェクト内の CSV のテーブルを対象に、SQL ファイルごとに読み取り専用のクエリを一つ実行します。結果を宣言したスキーマと照合し、テーブルとしてデータセットに含めます。利用者に SQL ファイルや dbt は不要です。

ローカルビルドで生成した `dist/datapackage.json` の `resources` から、4 つのテーブルのうち売上テーブルを抜粋します。ハッシュは例示用です。実際の値は参照先のメタデータファイルから計算します。

```json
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
```

## 配布する依存先

レジストリからインストールした依存先を利用者と共有するには、SQL の別名とバージョンを含む参照を `resources` と同じ階層に追加します。

```json
{
  "fdl:dependencies": {
    "products": "@example/products@1.0.0"
  }
}
```

上の例は定義の一部です。ビルド時に各項目を [datapackage.lock](/ja/spec/lock) と照合し、未解決や不一致があれば停止します。配布用には解決済みの識別情報、不変の HTTPS 目録 URL とハッシュを記録します。他のインストール済みデータセットは含めません。

## テーブルごとのファイルの記述ルール

`SCHEMA.TABLE` に対して、プロジェクトのルートから次のどちらか一つを任意で追加できます。

- `SCHEMA/TABLE.fdl.yml` に YAML で記述します。
- `SCHEMA/TABLE.fdl.md` の冒頭に同じ YAML を frontmatter として記述します。残りの本文は配布物の `docs/SCHEMA/TABLE.md` に入ります。

`name: TABLE` でテーブル名を指定します。任意項目の `title` と `description` はテーブルの表示名と説明です。`columns` の各要素では既存の列を `name` で指定し、必要に応じて `title` と `description` を付けます。`schema.fields` の列順と型は維持します。

テーブルや列が存在しない、テーブル名が一致しない、キーや列指定が重複する、同じテーブルに両形式がある、ガイドの出力先が重複する場合はビルドに失敗します。JSON と YAML に同じ項目があっても、値が同じなら受け付けます。値が異なる場合は両方のパスと項目名を示して停止します。テーブルごとのファイルは FDL の作成用の拡張です。配布時は Data Package の標準項目に説明をまとめます。

## ビルド結果

`fdl build` は `run`、`test`、`commit` を順に実行します。ローカルの `dist/datapackage.json` には `version` を含めません。データセット名、説明、テーブル名、列定義を引き継ぎ、各テーブルの参照先を固定した Iceberg メタデータファイルに変更して、そのファイルのハッシュを記録します。

`fdl tag 1.0.0` はコミットに名前を付けるだけです。`fdl publish` や `fdl export --site` でタグを指定すると、[配布用のデータセット](/ja/spec/)の `datapackage.json` に `"version": "1.0.0"` が入ります。

## カタログの定義

`fdl init city-catalog --catalog` でカタログの下書きを作ります。`fdl add URL` でリリースを追加すると、URL と、取得したファイルの SHA-256 が `resources` に残ります。以下のハッシュは例示用です。

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "profile": "data-package-catalog",
  "name": "city-catalog",
  "title": "City data",
  "resources": [
    {
      "name": "population-1",
      "profile": "data-package",
      "format": "json",
      "path": "https://data.example.org/population/versions/1.1.0/datapackage.json",
      "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
    }
  ]
}
```

- `$schema` は [Data Package 2.0](https://datapackage.org/standard/data-package/) を指定します。初期化直後は `resources: []` の下書きです。最初のリリースを追加すると `$schema` が入ります。ビルドには 1 件以上必要です。
- `profile` は [Data Catalog レシピ](https://datapackage.org/recipes/data-catalog/) に従い、ルートで `data-package-catalog`、各参照で `data-package` とします。FDL はこの組み合わせを独自に検証します。
- `path` は配布済みの `datapackage.json` の固定 HTTPS URL です。`hash` はそのファイル全体を対象とします。内容が変わった場合はビルドを停止します。
- 各 `name` はカタログ内で一意の別名です。例えば `population-1` と `population-2` の参照先がどちらも `population` なら、[DCAT 3 の一覧](/ja/spec/catalog)では同じデータセットの別バージョンとして掲載します。同じデータセット名とバージョンに異なる URL やハッシュは指定できません。

掲載を終了するには該当する項目を削除し、再ビルドします。公開元のファイルやレジストリの登録は残ります。
