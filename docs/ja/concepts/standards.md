---
title: FDL のアーキテクチャ
sidebar:
  label: アーキテクチャ
---

公開者は関連するテーブルを一つの[データセット](/ja/concepts/datasets)にまとめ、バージョンを付けて公開します。利用者はそのバージョンをプロジェクトの依存関係に加えます。

![市が人口統計をレジストリに公開し、地図アプリがバージョン 1.1.0、調査レポートが 1.0.0 を使う例。](/architecture-ja.svg)

例えば、市の担当者は、[ビルド](/ja/concepts/storage)で保存したコミットに `1.1.0` の[タグ](/ja/concepts/versioning)を付けます。これを[レジストリ](/ja/concepts/registries)に公開すると、利用者は `@city/population@1.1.0` を指定してインストールできます。

地図アプリで[依存先を更新](/ja/guides/dependencies)しても、調査レポートの `datapackage.lock` には `1.0.0` が残ります。どちらのプロジェクトも、市の開発用データベースに接続せずに人口統計を集計できます。

## 名前からテーブルを開くまで

![レジストリまたは URL から目録を開き、Iceberg を経由して Parquet を読む。](/lookup-ja.svg)

データセット名とバージョンを指定すると、FDL は[レジストリ](/ja/concepts/registries)でそのデータセットのバージョン一覧を開き、該当するリリースの `datapackage.json` を探します。URL やパスから直接開くこともできます。インストール時に、FDL は選んだリリースを [datapackage.lock](/ja/spec/lock) に記録します。

## 配布ファイルの中身

| ファイル | 内容 | 規格 |
| --- | --- | --- |
| `datapackage.json` | テーブル名と、各テーブルの Iceberg メタデータの場所。 | [Data Package 2.0](https://datapackage.org/standard/data-package/) |
| Iceberg メタデータ | 読み込むファイルと削除済みの行を特定する情報。 | [Apache Iceberg](https://iceberg.apache.org/spec/) |
| Parquet ファイル | 地域名や人口など、列ごとに保存したデータ。 | [Apache Parquet](https://parquet.apache.org/docs/overview/) |
