---
title: FDL のアーキテクチャ
sidebar:
  label: アーキテクチャ
---

作成者は、表の定義とデータファイルを一つの[リリース](/ja/concepts/versioning)にまとめて配布します。利用者は作成者のデータベースに接続せず、手元で表を検索・集計できます。

![作成者が表をビルドし、リリースを配布する。利用者はブラウザーで SQL を実行する。](/architecture-ja.svg)

[Getting Started](/ja/getting-started) では、[ビルド](/ja/concepts/storage)時に注文と商品を結合します。利用者はその結果を `main.sales` という表名で参照できます。

ブラウザーの[カタログ](/ja/reference/catalog)では、FDL.js がリリースと表名を対応付け、Icebird が表を読み取って SQL を実行します。

## 名前から表を開くまで

![レジストリまたは URL から目録を開き、Iceberg を経由して Parquet を読む。](/lookup-ja.svg)

データセット名とバージョンを指定すると、FDL は[レジストリ](/ja/concepts/registries)で `datapackage.json` を探します。URL やパスから直接開くこともできます。インストール時に、FDL は選んだリリースを [datapackage.lock](/ja/spec/lock) に記録します。

## 採用している仕様


| 仕様 | 役割 |
| --- | --- |
| [Data Package 2.0](https://datapackage.org/standard/data-package/) | 表の名前と参照先を `datapackage.json` に記録します。 |
| [Apache Iceberg](https://iceberg.apache.org/spec/) | 指定した時点の表を構成するファイルと削除済みの行を特定します。 |
| [Apache Parquet](https://parquet.apache.org/docs/overview/) | データを列ごとに保存します。 |
