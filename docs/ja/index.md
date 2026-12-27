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

公開したバージョンは、それぞれの URL で読み続けられるので、読む人はバージョンを固定できます。番号は変更の種類を表します。メジャーは何かを削除したか型を変えたとき、マイナーは何かを追加したとき、パッチはデータだけが変わったときに上がります。

## 向いている用途

FDL は、公開されて多くの人が読み、少数の人が書くデータのためのものです。

- バージョンごとに公開するオープンデータや統計
- 定期実行のジョブが作り直して公開するデータセット
- 読む人が、使ったバージョンを正確に示す必要があるデータセット

FDL はトランザクションのあるデータベースではありません。2 人が同時に公開した場合は、ストアが順番を決めます。一方が次の番号を取り、もう一方は一覧を読み直してその次の番号を取ります。

## ドキュメントの構成

- [はじめての公開](/ja/getting-started)は、空のフォルダから CSV ファイルを公開し、DuckDB で読みます
- [チュートリアル](/ja/tutorials/census)では、2 つのテーブルを公開し、5 つのバージョンにわたって更新し、間違いを元に戻します
- [公開する](/ja/guides/publishing)は、`fdl init` から `fdl publish` までの各手順、S3 互換ストレージの公開先、説明の書き方を扱います
- [GitHub Pages で公開する](/ja/guides/github-pages)では、GitHub Actions で公開のデータセットを毎日更新します
- [バージョン](/ja/guides/versions)は、バージョン番号、以前のバージョンへの戻し方、バージョンのデータの削除を扱います
- [読む](/ja/guides/reading)は、DuckDB で最新のバージョンと固定したバージョンを読む方法を扱います
- [FDL 0.x からの移行](/ja/guides/migrating-from-v1)は、既存のデータセットを新しい配置で公開します
- [配置](/ja/spec/layout)は、公開先のファイルの一覧です
- [コマンド](/ja/reference/cli)は、すべてのコマンドの一覧です
