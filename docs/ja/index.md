---
title: FDL
sidebar:
  label: はじめに
description: データセットを静的ファイルとして公開し、Apache Iceberg のリーダーが HTTP で問い合わせられるようにします。
---

FDL は、静的ファイルを配信できる場所からデータセットを公開します。CDN の後ろのバケットでも、Web サーバーの後ろのフォルダでも公開できます。読む人は、DuckDB などの標準の [Apache Iceberg](https://iceberg.apache.org/) リーダーで、HTTP 経由で問い合わせます。動かしておくサーバーはありません。

```
https://data.example.org/shop/
  datapackage.json                  バージョンの一覧
  commits/<commit>.json             1 つのコミットの中身（テーブル、ファイル、説明）
  catalog/<commit>/main.sales/metadata/v1.metadata.json
                                    1 つのテーブルの Iceberg メタデータ
  tables/…                          データファイル（Parquet）
  assets/<SHA-256>                  README.md などの文書
  profiles/<SHA-256>.json           テーブルごとの要約
```

FDL 2 はプレビューです。コマンドと、公開先に置くファイルは、リリースの間で変わることがあります。

## FDL がすること

- `fdl commit` は、テーブルとその説明を、変更できないコミットとして固定します
- `fdl push` は、コミットを公開先にコピーし、テーブルごとに Iceberg メタデータを書きます
- `fdl publish` は、公開先にまだ無いコミットを先に push し、コミットに `1.2.0` のようなバージョン番号を付け、最新のバージョンにします

読む人は URL でバージョンを固定できます。公開先は、公開者がデータを削除するか公開を取り下げるまで、そのバージョンを保持します。[バージョン番号](/ja/guides/versions)は変更の種類を示します。通常、テーブルや列の削除、型の変更ではメジャーバージョンが上がります。テーブルや列の追加、説明の変更ではマイナーバージョンが上がります。データだけの変更ではパッチバージョンが上がります。

## 向いている用途

FDL は、公開されて多くの人が読み、少数の人が書くデータのためのものです。

- バージョンごとに公開するオープンデータや統計
- 定期実行のジョブが作り直して公開するデータセット
- 読む人が、使ったバージョンを正確に示す必要があるデータセット

FDL はスナップショットを公開します。データベースのトランザクションは扱いません。2 人が同じバージョン番号で公開しようとすると、一方がその番号を取得します。もう一方は一覧を読み直して次の番号を選びます。

## ドキュメントの構成

- [はじめての公開](/ja/getting-started)は、空のフォルダから CSV ファイルを公開し、DuckDB で読みます
- [チュートリアル](/ja/tutorials/census)では、2 つのテーブルを公開し、5 つのバージョンにわたって更新し、間違いを元に戻します
- [公開する](/ja/guides/publishing)は、`fdl init` から `fdl publish` までの各手順、S3 互換ストレージの公開先、説明の書き方を扱います
- [ジオメトリ列とファイルを参照する列](/ja/guides/geometry-and-assets)では、図形と各行が参照するファイルを公開します
- [dbt のモデルを公開する](/ja/guides/dbt)では、モデルとその説明を取り込みます
- [GitHub Pages で公開する](/ja/guides/github-pages)では、GitHub Actions で公開のデータセットを毎日更新します
- [バージョン](/ja/guides/versions)は、バージョン番号、以前のバージョンへの戻し方、バージョンのデータの削除を扱います
- [読む](/ja/guides/reading)は、DuckDB で最新のバージョンと固定したバージョンを読む方法を扱います
- [上流のデータセットとミラー](/ja/guides/upstreams)では、バージョンをコピーし、ビルドに使うデータセットのバージョンを記録します
- [FDL 0.x からの移行](/ja/guides/migrating-from-v1)は、既存のデータセットを新しい配置で公開します
- [配置](/ja/spec/layout)は、公開先のファイルの一覧です
- [コマンド](/ja/reference/cli)は、すべてのコマンドの一覧です
- [説明ファイルの JSON Schema](/ja/reference/descriptions)では、各定義を参照し、ファイルをまとめて検証します
