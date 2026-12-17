---
title: 静的データベース
---

静的データベース（Static Database）は、次の 3 つを組み合わせて、データの配信とクエリの実行を分けるアーキテクチャです。

1. オープンなデータ形式（Open Data Formats）で保存します。例えば、行を Parquet ファイルに保存し、Iceberg や DuckLake で複数のファイルを一つの表として管理します。
2. オブジェクトストレージ（Object Storage）から配信します。Amazon S3 や Cloudflare R2 などにファイルを置き、HTTP で読み取れるようにします。
3. 組み込み型クエリエンジン（Embedded Query Engines）で検索・集計します。例えば、アプリ内の DuckDB やFDL のカタログに組み込まれた Icebird がファイルを直接読み、SQL を実行します。

利用者は、同じファイルを使って自由に集計方法を変えられます。公開者は集計ごとに API を追加する必要がなく、利用者全員の SQL を処理するデータベースサーバーも不要です。

## 静的データベースの活用例

[オープンデータの公開](/ja/use-cases/open-data)では、利用者がブラウザーで地域別や年度別に集計できます。[サーバーレス検索](/ja/use-cases/search)では、閲覧中のページからデータを直接読み込み、条件に合う行を絞り込めます。

## FDL の役割

FDL は静的データベースを作って配布するツールの一つです。`fdl build` で CSV や SQL モデルから [Iceberg の表を含むデータセット](/ja/concepts/storage)を作り、`fdl export --site` で[ブラウザー用の閲覧画面](/ja/guides/site)も出力できます。

FDL が使うファイル形式と読み取りの流れは、[FDL のアーキテクチャ](/ja/concepts/standards)を参照してください。

FDL を使わずに構築する例や、この構成が実用的になった背景は [staticdatabase.org](https://staticdatabase.org/ja/) で紹介しています。
