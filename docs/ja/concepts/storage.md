---
title: ビルドとリリースの仕組み
---

プロジェクトで元データやモデルを編集しても、配布済みのリリースは変わりません。同じストレージに両方を保存できます。

## DuckDB と DuckLake で表を作る

`fdl build` は DuckDB で SQL を実行し、[DuckLake](https://ducklake.select/docs/stable/specification/introduction) の作業用カタログに表の構造とファイルの一覧を記録します。カタログサーバーを起動せずに、行の更新や [dbt モデルの実行とテスト](/ja/guides/dbt) ができます。

FDL は、ある時点のデータベースの状態を記録した DuckLake のスナップショットから、配布する表をまとめて取り出します。例えば、注文の明細と売上の集計に同じ時点のデータを使えます。

## Apache Iceberg で表を配布する

配布用の `datapackage.json` は、表ごとに Iceberg メタデータの場所を示します。読み取りツールはこのメタデータから、読み込む Parquet ファイルと除外する削除済みの行を特定します。作成者の DuckLake カタログは不要です。

互換性があり、内容が変わらない Parquet ファイルは共有できます。行や列を正しく再現できない場合は、FDL が該当するデータを書き出します。過去のリリースが参照するファイルも、そのリリースと一緒に残します。

## データセットのバージョンを固定する

Iceberg は表ごとにスナップショットを管理します。FDL は複数の表と説明、[統計](/ja/reference/profiles)を一つのリリースにまとめます。インストール時に選んだリリースを [datapackage.lock](/ja/spec/lock) に記録し、[依存先を更新](/ja/guides/dependencies)するまで同じバージョンを使います。

リモートにデータを置く方法は [保存先と読み取り](/ja/reference/storage)、目録の各項目は [データセットの配布形式](/ja/spec/) を参照してください。
