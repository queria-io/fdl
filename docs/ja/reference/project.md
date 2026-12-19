---
title: datapackage.json
---

データセットを作るときに編集するのは、プロジェクト直下の `datapackage.json` です。一つのプロジェクトで一つの[データセット](/ja/concepts/datasets)を定義します。入力ファイルや列の定義には Data Package 2.0 の標準項目を使い、FDL の拡張項目には `fdl:` を付けます。

## 開発用の定義

`fdl init` の直後は `resources` が空で、`$schema` はありません。[CSV からテーブルを作る](/ja/guides/csv)の例では、最初の入力ファイルを次のように登録します。

```sh
fdl add data/places.csv --table main.places --type postal_code=string
```

登録後の `datapackage.json` は次のとおりです。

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

`datapackage.json` をバージョン管理し、依存先があれば `datapackage.lock` も一緒に保存します。手元の `.fdl/` と生成物の `dist/`、`site/` は除外します。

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

CSV または Parquet ファイルごとに `resources` に要素を追加します。`type` は `table` とし、`name` には重複しない `スキーマ名.テーブル名` を指定します。`path` はこのファイルからの相対パスです。CSV の場合は `format` を `csv` とし、`schema.fields` に見出しの順で列を並べます。CSV は UTF-8 で、列名の重複は認めません。Parquet の場合は `format` に `parquet` を指定します。

区切り文字（`delimiter`）など、CSV の読み取り設定は [Table Dialect](https://datapackage.org/standard/table-dialect/) に従って `dialect` に記述します。入力 CSV だけに適用します。

| 型 | 値 |
| --- | --- |
| `string` | 空白と先頭のゼロを保持する UTF-8 文字列 |
| `integer` | 符号付き 64 ビット整数 |
| `number` | 64 ビット浮動小数点数 |
| `boolean` | 真偽値 |

引用符のない空欄は null、引用符で囲んだ空欄は空文字列です。変換エラーにはファイル、行、列が表示されます。該当する値か宣言した型を修正して再ビルドしてください。

## fdl:scripts

[スクリプトで CSV を生成する](/ja/guides/scripts)例では、`town_counts` のプロジェクトで次の項目を `resources` と同じ階層に追加します。入力ファイルがすでにある場合は省略できます。

```json
{
  "fdl:scripts": {
    "build": "python3 count_towns.py"
  }
}
```

生成先の `town_counts.csv` をリソースの `path` に指定します。`fdl build` は取り込み前に `build` を一度だけ実行します。`fdl run build` はスクリプトだけを実行し、`fdl commit` はスクリプトを実行せずに既存のファイルを取り込んで検証します。

コマンドはプロジェクトのルートで OS のシェルを通して実行します。必要なツールは開発者が用意します。第三者のプロジェクトをビルドする前にコマンドと参照先のコードを確認してください。配布用ファイルに `fdl:scripts` は含めません。

## fdl:dependencies

`fdl install` で取得しただけのデータセットは、配布用の依存先にはなりません。例えば、別のプロジェクトから売上データを参照し、その依存関係も配布する場合は、まずバージョンと別名を指定して取得します。

```sh
fdl install example/coffee_shop@1.0.0 --as cafe
```

次に、開発用の `datapackage.json` で `resources` と同じ階層に次の項目を追加します。キーは SQL で使う別名、値は `handle/dataset@version` です。

```json
{
  "fdl:dependencies": {
    "cafe": "example/coffee_shop@1.0.0"
  }
}
```

ビルド時に宣言と [datapackage.lock](/ja/spec/lock) を照合し、未解決や不一致があれば停止します。配布用の `fdl:dependencies` には、宣言した別名ごとに `publisher`、`name`、`version`、固定の HTTPS 目録 URL（`descriptor`）、`hash` を記録します。

## テーブルごとの説明ファイル

`SCHEMA.TABLE` に対して、プロジェクトのルートから次のどちらか一つを任意で追加できます。[説明ファイルの作成例](/ja/guides/metadata)も参照してください。

- `SCHEMA/TABLE.fdl.yml` に YAML で記述します。
- `SCHEMA/TABLE.fdl.md` の冒頭に同じ YAML を frontmatter として記述します。残りの本文は配布物の `docs/SCHEMA/TABLE.md` に入ります。

`name: TABLE` でテーブル名を指定します。任意項目の `title` と `description` はテーブルの表示名と説明です。`columns` の各要素では既存の列を `name` で指定し、必要に応じて `title` と `description` を付けます。`schema.fields` の列順と型は維持します。

テーブルや列が存在しない、テーブル名が一致しない、キーや列指定が重複する、同じテーブルに両形式がある、ガイドの出力先が重複する場合はビルドに失敗します。JSON と YAML に同じ項目があっても、値が同じなら受け付けます。値が異なる場合は両方のパスと項目名を示して停止します。テーブルごとのファイルは FDL の作成用の拡張です。配布時は Data Package の標準項目に説明をまとめます。

## ビルド結果と配布用の目録

`fdl build` や `fdl commit` が生成する `dist/datapackage.json` には、直近のコミットのテーブルが並びます。各テーブルの `path` は、この目録を基準とした Iceberg メタデータファイルへの相対パスです。入力 CSV の `dialect` や `fdl:scripts` は残りません。

`fdl tag 1.0.0` を実行しても `dist/datapackage.json` に `version` は入りません。`fdl publish` や `fdl export --site` でそのタグを指定すると、[配布用の目録](/ja/spec/)に `"version": "1.0.0"` が入ります。

次は [coffee_shop の配布用の目録](/examples/coffee_shop/1.0.0/datapackage.json)の `resources` から売上テーブルを抜粋したものです。`hash` と任意項目の `bytes` は、`path` が指すメタデータファイルの SHA-256 とバイト数です。

```json
{
  "name": "main.sales",
  "type": "table",
  "format": "iceberg",
  "path": "tables/main/sales/metadata/00001.metadata.json",
  "hash": "sha256:595875cf946d049a23deeacbf91694263d15a634d969d291f571dd6531058501",
  "bytes": 1244,
  "schema": {
    "fields": [
      {
        "name": "product",
        "type": "string"
      },
      {
        "name": "units",
        "type": "integer"
      },
      {
        "name": "revenue",
        "type": "integer"
      }
    ]
  }
}
```
