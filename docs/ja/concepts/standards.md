---
title: FDL のアーキテクチャ
sidebar:
  label: アーキテクチャ
---

FDL では、作成者が表を作る環境と、利用者が表を読む環境を分けられます。両者をつなぐのは、表の目録とデータファイルをまとめた[リリース](/ja/concepts/versioning)です。

![作成者が表をビルドし、リリースを配布する。利用者は手元で SQL を実行する。](/architecture-ja.svg)

例えば [Getting Started](/ja/getting-started) の `main.sales` は、作成者が注文と商品を結合して作った売上表です。利用者は作成者の DuckLake に接続せず、配布された表をその名前で検索できます。

ブラウザーの[カタログ](/ja/reference/catalog)では、FDL.js がリリースと表名を対応付け、Icebird が表を読み取って SQL を実行します。図の DuckDB は、同じリリースを[手元の DuckDB から直接読む](/ja/integrations/duckdb)場合の経路です。

## 名前から表を開くまで

![レジストリまたは URL から目録を開き、Iceberg を経由して Parquet を読む。](/lookup-ja.svg)

[レジストリ](/ja/concepts/registries)の役割は、名前とバージョンから目録の場所を探すことです。目録の URL やパスが分かれば直接開けます。プロジェクトにインストールすると、選んだリリースが [datapackage.lock](/ja/spec/lock) に記録されます。

## 採用している仕様と形式

配布用の目録から表の値を読み取るまでに、次の 3 つの仕様を使います。

| 仕様 | 役割 |
| --- | --- |
| [Frictionless Data Package 2.0](https://datapackage.org/standard/data-package/) | データセットの目録。どんな表があり、どこから開けるかを記述します。 |
| [Apache Iceberg](https://iceberg.apache.org/spec/) | 表の形式。指定した時点の表を構成するファイルや、削除済みの行を特定します。 |
| [Apache Parquet](https://parquet.apache.org/docs/overview/) | データファイルの形式。表の値を列ごとにまとめて保存します。 |

## Data Package と datapackage.json

Data Package は、データとその説明をまとめて共有するための仕様です。FDL では、その目録を `datapackage.json` に記述します。売上表の名前や列の型も、同じ規格に含まれる次の仕様で表現できます。

- [Data Resource](https://datapackage.org/standard/data-resource/) は、目録の `resources` に並ぶ一つの項目を定義します。配布用の目録では、`name` が `main.sales` の項目を探すと、`path` からその表の Iceberg メタデータを開けます。
- [Table Schema](https://datapackage.org/standard/table-schema/) は、表の列や制約を記述する仕様です。売上表の `schema.fields` には、`product`、`units`、`revenue` の列名と型が並びます。

[開発用の目録](/ja/reference/project)でも同じ仕様を使います。例えば、入力が CSV の場合は [Table Dialect](https://datapackage.org/standard/table-dialect/) で区切り文字などを指定できます。ビルド後の表を読む人が CSV の設定を知る必要はありません。

## DuckLake はどこで使うのか

作成者が [ビルド](/ja/concepts/storage)するとき、DuckDB が SQL を実行し、[DuckLake](https://ducklake.select/docs/stable/specification/introduction) が作業中の表とその変更を管理します。FDL は同じ時点の表を取り出し、配布用の目録から各表の Iceberg メタデータを参照できるようにします。利用者には作成者の DuckLake カタログは不要です。

## FDL が追加で定めること

例えば、Iceberg のスナップショットは表ごとに決まります。売上表と、その集計に使った注文表をどの組み合わせで配布するかは、FDL のリリースで決まります。

- [データセットの配布形式](/ja/spec/)で、`schema.table` という名前の付け方と、各表の参照先をまとめて記録する方法を定めます。
- 開発用の `fdl:build` には、入力から表を作る手順を記述します。配布用の目録には含めません。
- [datapackage.lock](/ja/spec/lock) は、プロジェクトが選んだ依存先のリリースを記録します。
- [レジストリのプロトコル](/ja/spec/registry)は、名前とバージョンから目録を探す方法を定めます。目録の URL が分かっていれば、レジストリを経由せずに開けます。
