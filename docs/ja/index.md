---
title: FDL · Frozen Data Lake
sidebar:
  label: Overview
---

FDL（Frozen Data Lake）は、データセットのパッケージマネージャーです。npm でライブラリを使うように、名前とバージョンを指定して、公開されたデータセットを自分のプロジェクトに追加できます。

例えば、市が公開した人口統計を地図アプリと調査レポートで使うとします。アプリは毎月の更新を取り込み、レポートは発表時のデータで集計を再現できます。どのバージョンを使うかは、プロジェクトごとに決められます。

FDL はデータセットを[静的データベース](/ja/concepts/static-database)として配布します。利用者は手元で SQL を実行でき、公開者はクエリ用のサーバーを運用せずに済みます。

[データセットの公開から利用までの仕組み](/ja/concepts/standards)

## FDL でできること

- [CSV を取り込む](/ja/guides/csv)か、[スクリプトでデータを作成](/ja/guides/scripts)して、[テーブルや列に説明を付ける](/ja/guides/metadata)。
- 関連するテーブルを[一つのデータセット](/ja/concepts/datasets)として配布し、[同じバージョン](/ja/guides/dependencies)で分析を再現する。
- [閲覧画面付きの静的サイト](/ja/guides/site)を公開したり、[DuckDB](/ja/integrations/duckdb) からデータセットを直接開いたりする。
- [レジストリに公開](/ja/guides/registry)して、カタログからデータセットを探せるようにする。

## サンプルをブラウザーで開く

[FDL をインストール](/ja/getting-started)したら、次のコマンドでサンプルをビルドします。

```sh
fdl init --example
cd coffee_shop
fdl build
fdl preview
```

表示された URL をブラウザーで開くと、テーブルを閲覧したり SQL を実行したりできます。

[Getting Started](/ja/getting-started) では、カタログでテーブルや列の定義を確認し、データセットを URL で共有します。

ファイル配布、API、データベースへの直接接続との違いは [Why FDL?](/ja/why-fdl) をご覧ください。
