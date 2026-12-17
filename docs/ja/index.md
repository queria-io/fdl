---
title: FDL · Frozen Data Lake
---

FDL（Frozen Data Lake）は、データセットを開発し、バージョンを管理して、[静的データベース](/ja/concepts/static-database)として公開・共有するツールです。

データベースをそのまま共有すれば、受け取った人は表の名前を指定して SQL で検索・集計できます。公開者が用意するのはファイルの配布先だけです。利用者のクエリを処理するサーバーは必要ありません。

## FDL でできること

- [CSV](/ja/guides/csv) や [dbt モデル](/ja/guides/dbt)から表を作り、[表や列に説明を付ける](/ja/guides/metadata)。
- 関連する表を[一つのデータセット](/ja/concepts/datasets)として配布し、[同じバージョン](/ja/guides/dependencies)で分析を再現する。
- [閲覧画面付きの静的サイト](/ja/guides/site)を公開したり、[DuckDB](/ja/integrations/duckdb) からデータセットを直接開いたりする。

## サンプルをブラウザーで開く

[FDL をインストール](/ja/getting-started)したら、次のコマンドでサンプルをビルドします。

```sh
fdl init --example
cd coffee_shop
fdl build
fdl preview
```

表示された URL を開くと、ブラウザーで表を閲覧し、SQL を実行できます。

[Getting Started](/ja/getting-started) では、データセットのカタログを開き、表や列の定義を確認してから、データセットを URL で共有する方法を紹介します。

ファイル配布、API、データベースへの直接接続との違いは [Why FDL?](/ja/why-fdl) で比較できます。
