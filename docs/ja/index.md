---
title: FDL · Frozen Data Lake
---

FDL（Frozen Data Lake）は、データセットを開発・バージョン管理し、[静的データベース](/ja/concepts/static-database)として配布するツールです。

利用者はテーブル名を指定して、手元で SQL を実行できます。公開者はファイルの配布先を用意すれば、クエリ用のサーバーを運用せずに済みます。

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
