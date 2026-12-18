---
title: FDL のアーキテクチャ
sidebar:
  label: アーキテクチャ
---

FDL は、開発中のテーブルを DuckLake で管理し、配布するテーブルを Apache Iceberg 形式で書き出します。

DuckLake は行の追加や訂正をトランザクションで管理します。FDL は[コミット時](/ja/concepts/storage)に、同じ時点の各テーブルを読み取るための Iceberg メタデータを生成します。利用者は作成者の DuckLake に接続せず、[リリース](/ja/concepts/versioning)に含まれるファイルだけで検索・集計できます。

![DuckLake で更新したテーブルを、FDL がコミット時に Iceberg 形式にまとめます。利用者は配布されたファイルをブラウザーで読み取ります。](/architecture-ja.svg)

データ本体は Parquet ファイルに入っています。[再利用の条件](/ja/concepts/storage)を満たせば、開発中と配布用で同じファイルを使えます。例えば、公開できない行がファイルに残っている場合は、配布できる行だけを別に書き出します。

ブラウザーの[カタログ](/ja/reference/catalog)では、FDL.js がリリースとテーブル名を対応付け、Icebird がテーブルを読み取って SQL を実行します。

## 名前からテーブルを開くまで

![レジストリまたは URL から目録を開き、Iceberg を経由して Parquet を読む。](/lookup-ja.svg)

データセット名とバージョンを指定すると、FDL は[レジストリ](/ja/concepts/registries)でそのデータセットのバージョン一覧を開き、該当するリリースの `datapackage.json` を探します。URL やパスから直接開くこともできます。インストール時に、FDL は選んだリリースを [datapackage.lock](/ja/spec/lock) に記録します。

## 配布ファイルの中身

| ファイル | 内容 | 規格 |
| --- | --- | --- |
| `datapackage.json` | テーブル名と、各テーブルの Iceberg メタデータの場所。 | [Data Package 2.0](https://datapackage.org/standard/data-package/) |
| Iceberg メタデータ | 読み込むファイルと削除済みの行を特定する情報。 | [Apache Iceberg](https://iceberg.apache.org/spec/) |
| Parquet ファイル | 商品名や売上金額など、列ごとに保存したデータ。 | [Apache Parquet](https://parquet.apache.org/docs/overview/) |
