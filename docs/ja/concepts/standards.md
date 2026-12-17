---
title: FDL のアーキテクチャ
sidebar:
  label: アーキテクチャ
---

FDL では、作成者が表を作る環境と、利用者が表を読む環境を分けられます。両者をつなぐのは、表の目録とデータファイルをまとめた[リリース](/ja/concepts/versioning)です。

![作成者が表をビルドし、リリースを配布する。利用者はブラウザーで SQL を実行する。](/architecture-ja.svg)

例えば [Getting Started](/ja/getting-started) の `main.sales` は、[ビルド](/ja/concepts/storage)時に注文と商品を結合して作る売上表です。利用者は配布された表を `main.sales` という名前で検索できます。

ブラウザーの[カタログ](/ja/reference/catalog)では、FDL.js がリリースと表名を対応付け、Icebird が表を読み取って SQL を実行します。

## 名前から表を開くまで

![レジストリまたは URL から目録を開き、Iceberg を経由して Parquet を読む。](/lookup-ja.svg)

[レジストリ](/ja/concepts/registries)の役割は、名前とバージョンから目録の場所を探すことです。目録の URL やパスが分かれば直接開けます。プロジェクトにインストールすると、選んだリリースが [datapackage.lock](/ja/spec/lock) に記録されます。

## 採用している仕様と形式

配布用の目録から表の値を読み取るまでに、次の 3 つの仕様を使います。

| 仕様 | 役割 |
| --- | --- |
| [Data Package 2.0](https://datapackage.org/standard/data-package/) | データセットの目録。どんな表があり、どこから開けるかを記述します。 |
| [Apache Iceberg](https://iceberg.apache.org/spec/) | 表の形式。指定した時点の表を構成するファイルや、削除済みの行を特定します。 |
| [Apache Parquet](https://parquet.apache.org/docs/overview/) | データファイルの形式。表の値を列ごとにまとめて保存します。 |
