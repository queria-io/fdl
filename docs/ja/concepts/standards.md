---
title: FDL のアーキテクチャ
sidebar:
  label: アーキテクチャ
---

FDL では、関連するテーブルを一つの[データセット](/ja/concepts/datasets)にまとめ、読み取り専用のデータベースとして共有できます。利用者はプロジェクトごとに使うバージョンを選び、元のテーブル名や列の型をそのまま使って手元で SQL を実行します。

## 公開と更新の流れ

市が人口統計の `1.1.0` を公開し、[レジストリ](/ja/concepts/registries)の既定のバージョンを `1.0.0` から `1.1.0` に変更したとします。

![市が人口統計を公開した後、地図アプリは fdl update で 1.1.0 に更新し、調査レポートは指定した 1.0.0 を使い続けます。](/architecture-ja.svg)

市の担当者は [`fdl build`](/ja/concepts/storage) で手元にコミットを保存し、[`fdl tag`](/ja/concepts/versioning) でバージョンを付けます。`fdl publish` で配布するのはタグで選んだリリースだけです。開発履歴は市のリポジトリに残ります。

新しい版が公開されても、利用中のデータは自動では変わりません。`fdl install` でバージョンを省略した地図アプリは、[`fdl update`](/ja/guides/dependencies) で既定の版を取り込みます。`@1.0.0` を指定した調査レポートでは、人口統計は更新の対象外です。

## テーブル名からデータを読むまで

`fdl install` はレジストリで `city/population` のバージョン一覧を確認し、選んだ版と配布用の `datapackage.json` の場所、ハッシュを [datapackage.lock](/ja/spec/lock) に記録します。[配布用ファイルの URL やパス](/ja/guides/install)を直接指定した場合は、レジストリを経由しません。

調査レポートで [`fdl duckdb`](/ja/integrations/duckdb) を起動すると、FDL はロックファイルを読み、`1.0.0` を `population` という名前で接続します。

![調査レポートの population は 1.0.0 を参照します。配布用の datapackage.json から main.population の Iceberg メタデータをたどり、Parquet ファイルを読みます。](/lookup-ja.svg)

`population.main.population` の先頭はプロジェクト内の名前、残りの `main.population` はリリース内のテーブル名です。集計には配布されたファイルだけを使い、市の開発用データベースへの接続は不要です。

## 配布ファイルの中身

| ファイル | 内容 | 規格 |
| --- | --- | --- |
| `datapackage.json` | テーブル名と、各テーブルの Iceberg メタデータの場所。 | [Data Package 2.0](https://datapackage.org/standard/data-package/) |
| Iceberg メタデータ | 読み込むファイルと削除済みの行を特定する情報。 | [Apache Iceberg](https://iceberg.apache.org/spec/) |
| Parquet ファイル | 地域名や人口など、列ごとに保存したデータ。 | [Apache Parquet](https://parquet.apache.org/docs/overview/) |

## 静的データベース

市は人口統計のファイルを配信します。地域別に集計するか、年代別に集計するかは、利用者が手元で SQL を書いて決めます。市が利用者の SQL を処理するサーバーを運用する必要はありません。

このように、データをファイルで配信し、利用者の端末で検索や集計を行う仕組みを静的データベースと呼びます。詳しい仕組みや FDL 以外の実例は [staticdatabase.org](https://staticdatabase.org/ja/) で紹介しています。
