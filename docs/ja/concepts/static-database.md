---
title: 静的データベース
---

静的データベース（Static Database）では、公開者がデータをファイルとして配信し、利用者の端末で検索や集計を行います。

1. 公開者はオープンな形式でデータを保存します。例えば、Parquet ファイルを Iceberg や DuckLake で一つのテーブルとして管理します。
2. Amazon S3 や Cloudflare R2 などのオブジェクトストレージにファイルを置き、HTTP で配信します。
3. 利用者のアプリに組み込んだクエリエンジンがファイルを読み、SQL を実行します。FDL のカタログでは Icebird を使います。

利用者は同じデータを自由に集計できます。公開者は集計ごとに API を追加したり、SQL を処理するサーバーを運用したりする必要がありません。

## 静的データベースの活用例

[オープンデータの公開](/ja/use-cases/open-data)では、利用者がブラウザーで地域別や年度別に集計できます。[サーバーレス検索](/ja/use-cases/search)では、閲覧中のページからデータを直接読み込み、条件に合う行を絞り込めます。

## FDL の役割

`fdl build` で CSV や Parquet ファイルから [Iceberg のテーブルを含むデータセット](/ja/concepts/storage)を作ります。`fdl tag 1.0.0` でバージョンを付けると、`fdl export --site` で[閲覧画面](/ja/guides/site)とデータを一緒に出力できます。

[FDL のアーキテクチャ](/ja/concepts/standards)では、ファイル形式と読み取りの流れを説明します。

[staticdatabase.org](https://staticdatabase.org/ja/) では、静的データベースが実用的になった背景や FDL を使わない構築例を紹介しています。
