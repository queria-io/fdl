---
title: FDL
sidebar:
  label: はじめに
description: 分析用データセットを Data Package 2.0 と Apache Iceberg v3 の静的ファイルとして公開し、DuckDB や軽量な Parquet リーダーから HTTP 経由で読み取れるようにします。
---

FDL は、バージョン付きの分析用データセットを静的ファイルとして公開するためのレイアウト仕様と CLI です。CDN 配下の S3 互換バケット、Cloudflare R2、GitHub Pages、手元の Web フォルダのどこにでも配置できます。読み手はカタログサーバーやデータベースプロセスを動かさずに、[Apache Iceberg](https://iceberg.apache.org/) リーダー（DuckDB など）で SQL を実行したり、[Data Package 2.0](https://datapackage.org/) の目録と Parquet ファイルを Python・JavaScript・ブラウザから直接読み込んだりできます。

## FDL の特徴

- **サーバーレスな Static Database**: 公開したバージョンは不変の静的ファイル（Parquet・Apache Iceberg v3・静的 REST エンドポイント・Data Package 2.0）で構成されます。読み手は HTTP の `GET` リクエストと `Range` リクエストでデータへアクセスでき、CDN キャッシュも長期間維持できます。
- **DuckDB があってもなくても読める**: DuckDB や Spark から Iceberg REST カタログとして接続できるほか、DuckDB を使わない環境では `datapackage-<commit>.json` から Parquet ファイルと統計境界を読み、Polars・PyArrow・Frictionless・ブラウザや Cloudflare Workers 上の `hyparquet` で必要な行グループだけを取得できます。
- **データのパッケージ管理ワークフロー**: `fdl publish` がスキーマとデータの差分を判定し、SemVer 番号（`1.0.0` → `1.0.1` → `1.1.0` → `2.0.0`）を自動で付けます。下流のデータセットは `datapackage.json` に上流データセットの SemVer 範囲を宣言し、`fdl-lock.json` に正確なコミットと SHA-256 ハッシュを固定して再現可能なビルドを行えます。
- **自己記述のメタデータカタログ**: テーブルと列の説明、多言語翻訳、ライセンス、識別子（`entities`）、リレーション、メトリクス、Markdown ガイドをビルドコードと同じリポジトリで管理できます。`fdl check` で検証し、`fdl export` で標準の Data Package 2.0 JSON として単体出力できます。
- **公開配信と非公開配信の両対応**: オープンデータの公開配信に加えて、Cloudflare Access・OAuth 2.0 / OIDC・API キーなどの認証プロキシ前段に配置すれば非公開データセットもそのまま運用できます。認証情報は目録やロックファイルに一切書き込みません。

## 公開先のファイル構成

```
https://data.example.org/shop/
  datapackage.json                  バージョン一覧（Data Package 2.0 Data Catalog）
  datapackage-<commit>.json         コミット目録（テーブル・ファイル・統計境界・説明）
  releases/<version>.json           公開履歴レコード
  catalog/<commit>/main.sales/metadata/v1.metadata.json
                                    テーブルごとの Apache Iceberg v3 メタデータ
  rest/                             静的な Iceberg REST カタログ
  tables/…                          不変の Parquet データファイル（バージョン間で共有）
  assets/<SHA-256>                  README.md・テーブルガイド・行から参照されるアセット
  profiles/<SHA-256>.json           テーブルのプレビューと列統計
```

## 5 コマンドで公開して読む

```sh
mkdir shop && cd shop
fdl init
fdl table add ../sales.csv
fdl host add
fdl publish -m "First sales"
```

手元のフォルダをローカルサーバーで配信し、DuckDB の接続 SQL を取得します。

```sh
fdl serve
# 別のターミナルで実行:
fdl url --sql
```

## 向いている用途

FDL は、少数の公開者がスナップショットを作成し、多数の利用者が読み取るデータセットに向いています。

- バージョン番号で引用できるオープンデータ・統計・マスタデータ
- 他のバージョン管理されたデータセットに依存し、`fdl-lock.json` で再現可能にビルドする派生データセット
- 定期実行の ETL や dbt の出力を、データウェアハウスやカタログサーバーを運用せずに HTTPS 配信する用途
- 認証ゲートウェイ越しに社内チーム間で共有する分析用データセット

FDL は複数クライアントからの同時トランザクション更新は扱いません。2 人の公開者が同じバージョン番号で同時に公開しようとした場合は、条件付き書き込みにより一方だけが成功し、もう一方はバージョン一覧を読み直して次の番号で再試行します。

## ドキュメント案内

### コンセプト
- [Static Database の設計](/ja/concepts/architecture) — Iceberg v3・Data Package 2.0・Parquet・SemVer ロックファイルの組み合わせ方
- [他ツールとの比較](/ja/concepts/comparison) — Git LFS・DVC・LakeFS・Hugging Face Datasets・DuckLake・マネージド Iceberg カタログとの使い分け

### まず試す
- [はじめての公開](/ja/getting-started) — 空のフォルダから CSV ファイルを公開し、DuckDB で読み取る
- [国勢調査チュートリアル](/ja/tutorials/census) — 2 つのテーブルを 5 バージョンにわたって更新し、差分確認と復元を行う

### ガイド
- [公開する](/ja/guides/publishing) — `fdl init` から `fdl publish` まで、S3 / R2 公開先、DuckLake を使った差分ビルド
- [メタデータとカタログの作成](/ja/guides/metadata) — `datapackage.json`・`*.fdl.yml` / `*.fdl.md`・多言語・ライセンス・エンティティ・メトリクス・`fdl export`
- [プライベート公開と認証](/ja/guides/authentication) — 認証プロキシ構成・`credentials.toml`・CI トークン・認証付き DuckDB クエリ
- [読む](/ja/guides/reading) — DuckDB・Polars / PyArrow・ブラウザの `hyparquet`・テーブルプロファイル
- [依存関係](/ja/guides/upstreams) — SemVer 範囲・`fdl-lock.json`・`fdl lock --verify`・`fdl run`
- [バージョン](/ja/guides/versions) — 自動 SemVer・`fdl diff`・`fdl restore`・`fdl expire`・`fdl repair`
- [ジオメトリ列とファイルを参照する列](/ja/guides/geometry-and-assets) — Iceberg v3 ジオメトリ列と行参照アセット
- [dbt のモデルを公開する](/ja/guides/dbt) — dbt モデルと説明の取り込み
- [GitHub Pages で公開する](/ja/guides/github-pages) — GitHub Actions による日次自動公開
- [FDL 0.x からの移行](/ja/guides/migrating-from-v1) — 既存の 0.x データファイルをコピーせずに FDL 2.0 レイアウトへ移行する

### 仕様・リファレンス
- [仕様](/ja/spec/layout) — ファイルレイアウト・メタデータ正規化・依存関係・認証情報の仕様
- [コマンド](/ja/reference/cli) — 全 CLI コマンド・オプション・環境変数一覧
- [説明ファイルの JSON Schema](/ja/reference/descriptions) — 6 種類の v2 JSON Schema と検証手順
