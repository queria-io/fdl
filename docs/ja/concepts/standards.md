---
title: FDL のアーキテクチャ
sidebar:
  label: アーキテクチャ
---

作成者は、テーブルの定義とデータファイルを一つの[リリース](/ja/concepts/versioning)にまとめて配布します。利用者は作成者のデータベースに接続せず、手元でテーブルを検索・集計できます。

![作成者がデータセットをビルドし、リリースを配布する。利用者はブラウザーで SQL を実行する。](/architecture-ja.svg)

[Getting Started](/ja/getting-started) では、[ビルド](/ja/concepts/storage)時に集計済みの `sales.csv` を取り込みます。利用者は `main.sales` というテーブル名で参照できます。

ブラウザーの[カタログ](/ja/reference/catalog)では、FDL.js がリリースとテーブル名を対応付け、Icebird がテーブルを読み取って SQL を実行します。

## 名前からテーブルを開くまで

![レジストリまたは URL から目録を開き、Iceberg を経由して Parquet を読む。](/lookup-ja.svg)

データセット名とバージョンを指定すると、FDL は[レジストリ](/ja/concepts/registries)で `datapackage.json` を探します。URL やパスから直接開くこともできます。インストール時に、FDL は選んだリリースを [datapackage.lock](/ja/spec/lock) に記録します。

## 採用している仕様


| 仕様 | 役割 |
| --- | --- |
| [DCAT 3](https://www.w3.org/TR/vocab-dcat-3/) | [データカタログ](/ja/concepts/catalogs)にデータセットと各バージョンの配布先を記録します。 |
| [Data Package 2.0](https://datapackage.org/standard/data-package/) | テーブル名と参照先を `datapackage.json` に記録します。 |
| [Apache Iceberg](https://iceberg.apache.org/spec/) | 指定した時点のテーブルを構成するファイルと削除済みの行を特定します。 |
| [Apache Parquet](https://parquet.apache.org/docs/overview/) | データを列ごとに保存します。 |
