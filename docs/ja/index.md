---
title: FDL
sidebar:
  label: はじめに
description: データセットを Data Package 2.0 と Apache Iceberg v3 の静的ファイルとして公開し、HTTP 経由で読み取れるようにします。
---

FDL は、静的ファイルを配信できる場所からデータセットを公開します。CDN の後ろの S3 互換バケット、GitHub Pages、Web サーバーの後ろのフォルダのどこでも公開できます。読む人は、DuckDB などの標準の [Apache Iceberg](https://iceberg.apache.org/) リーダーで HTTP 経由の問い合わせができるほか、DuckDB を使わずに [Data Package 2.0](https://datapackage.org/) の目録と Parquet ファイルを直接読むこともできます。動かしておくサーバーはありません。

```
https://data.example.org/shop/
  datapackage.json                  バージョンの一覧（Data Package 2.0 Data Catalog）
  datapackage-<commit>.json         1 つのコミットの中身（テーブル、ファイル、説明、統計境界）
  catalog/<commit>/main.sales/metadata/v1.metadata.json
                                    1 つのテーブルの Apache Iceberg v3 メタデータ
  rest/                             静的な Iceberg REST カタログ
  tables/…                          データファイル（Parquet）
  assets/<SHA-256>                  README.md などの文書と行から参照されるアセット
  profiles/<SHA-256>.json           テーブルごとの要約
```

## FDL がすること

- `fdl publish` は、必要に応じてデータセットの変更をコミットし、ファイルを公開先へ push して Apache Iceberg v3 メタデータと静的な REST エンドポイントを書き、`1.2.0` のような SemVer のバージョン番号を付けて最新のバージョンにします
- `fdl commit` と `fdl push` は、公開前に `fdl diff` で差分を確認したい場合や、データとメタデータを分けて公開したい場合に単独で使います
- `fdl dep`・`fdl lock`・`fdl update`・`fdl env`・`fdl run` は、上流データセットへの依存関係を SemVer 範囲とロックファイル（`fdl-lock.json`）で管理します
- `fdl export` は、正規化した Data Package 2.0 のメタデータを単体で出力します。データファイルがまだ無い状態でも `--meta-only` で出力できます

読む人は URL でバージョンを固定したり、`fdl-lock.json` にロックしたりできます。公開先は、公開者が `fdl expire` で削除するまでそのバージョンを保持します。[バージョン番号](/ja/guides/versions)は変更の種類を示します。テーブルや列の削除、型の変更ではメジャーバージョンが上がり、テーブルや列の追加や説明の変更ではマイナーバージョンが上がり、データだけの変更ではパッチバージョンが上がります。

## 向いている用途

FDL は、公開されて多くの人が読み、少数の人が書くデータのためのものです。

- バージョンごとに公開するオープンデータや統計
- ほかのバージョン管理されたデータセットに依存し、再現可能にビルドするデータセット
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
- [バージョン](/ja/guides/versions)は、バージョン番号、以前のバージョンへの戻し方、バージョンの削除を扱います
- [読む](/ja/guides/reading)は、DuckDB、軽量な Parquet / Data Package リーダー、認証付き公開先での読み方を扱います
- [依存関係](/ja/guides/upstreams)は、SemVer 範囲と `fdl-lock.json` による上流データセットの管理を扱います
- [FDL 0.x からの移行](/ja/guides/migrating-from-v1)は、既存のデータセットを FDL 2.0 の配置で公開します
- [仕様](/ja/spec/layout)は、ファイル配置、メタデータ、依存関係、認証情報、準拠条件を定義します
- [コマンド](/ja/reference/cli)は、すべてのコマンドと環境変数の一覧です
- [説明ファイルの JSON Schema](/ja/reference/descriptions)では、v2 の JSON Schema を参照し、ファイルをまとめて検証します
