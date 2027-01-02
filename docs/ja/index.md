---
title: FDL
sidebar:
  label: はじめに
description: 分析用データセットを FDL の目録と Apache Iceberg v3 の静的ファイルとして公開し、DuckDB などの Iceberg リーダーから HTTP 経由で読み取れるようにします。
---

FDL はデータのパッケージマネージャーです。複数の表やファイルをひとつの版として公開し、別のプロジェクトで使う版を固定できます。

| やりたいこと | 最初の操作 |
| --- | --- |
| 公開済みのデータを SQL で読む | [依存先を追加する](/ja/guides/upstreams) → `fdl install` |
| 同じ版で処理を再現する | [ロックを検証する](/ja/spec/dependencies) → `fdl install --frozen` |
| CSV からパッケージを作る | [はじめての公開](/ja/getting-started) → `fdl init`、`fdl add`、`fdl publish` |
| 公開済みの旧版を残して新形式に移る | [公開先の形式を確認する](/ja/guides/migrating-release-history) |

公開先には静的ファイルを配信できる HTTP ホストを使えます。表は [Apache Iceberg](https://iceberg.apache.org/) で読み取れます。説明や依存関係は [Data Package](https://datapackage.org/) の項目を利用した FDL の目録に記録します。

## FDL の特徴

- **サーバーレスな Static Database**: 公開したバージョンは不変の静的ファイル（Parquet・Apache Iceberg v3・静的 REST エンドポイント・FDL のメタデータ）で構成されます。読み手は HTTP の `GET` リクエストと `Range` リクエストでデータへアクセスでき、CDN キャッシュも長期間維持できます。
- **テーブルの読み方は 1 つ**: テーブルを含むバージョンには静的な Iceberg REST カタログがあります。DuckDB から接続するほか、ブラウザや Cloudflare Workers では Iceberg のライブラリで読めます。
- **データのパッケージ管理ワークフロー**: `fdl publish` がスキーマとデータの差分を判定し、SemVer 番号（`1.0.0` → `1.0.1` → `1.1.0` → `2.0.0`）を自動で付けます。下流のデータセットは `datapackage.json` に上流データセットの SemVer 範囲を宣言し、`fdl-lock.json` に正確なコミットと SHA-256 ハッシュを固定して再現可能なビルドを行えます。
- **自己記述のメタデータカタログ**: テーブルと列の説明、多言語翻訳、ライセンス、列のクラス URI、Markdown ガイドをビルドコードと同じリポジトリで管理できます。`fdl check` で検証し、`fdl export` でJSON として単体出力できます。
- **公開配信と非公開配信の両対応**: オープンデータの公開配信に加えて、Cloudflare Access・OAuth 2.0 / OIDC・API キーなどの認証プロキシを通して配信すれば非公開データセットもそのまま運用できます。認証情報は目録やロックファイルに一切書き込みません。

## 公開先のファイル構成

```
https://data.example.org/shop/
  datapackage.json                  バージョン一覧（FDL）
  datapackage-<commit>.json         コミット目録（テーブル・ファイル・説明）
  releases/<version>.json           公開履歴レコード
  catalog/<commit>/main.sales/metadata/v1.metadata.json
                                    テーブルごとの Apache Iceberg v3 メタデータ
  rest/<commit>/v1/                 静的な Iceberg REST カタログ
  tables/…                          不変の Parquet データファイル（バージョン間で共有）
  assets/<SHA-256>                  README.md・テーブルガイド・行から参照されるアセット
  profiles/<SHA-256>.json           テーブルのプレビューと列統計（任意）
```

## 5 コマンドで公開して読む

```sh
mkdir shop && cd shop
fdl init
fdl add ../sales.csv
fdl host add
fdl publish -m "First sales"
```

HTTP Range に対応するサーバーで `site` だけを配信します。例では Caddy を使います。別のターミナルで `fdl url` を実行すると、最新版の目録とカタログの固定 URL を JSON で取得できます。

```sh
caddy file-server --root site --listen 127.0.0.1:8000
# 別のターミナルで実行:
fdl url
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
- [Static Database の設計](/ja/concepts/architecture) — Iceberg v3・FDL のメタデータ・Parquet・SemVer ロックファイルの組み合わせ方

### まず試す
- [はじめての公開](/ja/getting-started) — 空のフォルダから CSV ファイルを公開し、DuckDB で読み取る
- [国勢調査チュートリアル](/ja/tutorials/census) — 2 つのテーブルを 5 バージョンにわたって更新し、差分確認と復元を行う

### ガイド
- [公開する](/ja/guides/publishing) — `fdl init` から `fdl publish` まで、S3 / R2 公開先、DuckLake を使った差分ビルド
- [メタデータとカタログの作成](/ja/guides/metadata) — `datapackage.json`・`*.fdl.yml` / `*.fdl.md`・多言語・ライセンス・列のクラス URI・`fdl export`
- [プライベート公開と認証](/ja/guides/authentication) — 認証プロキシ構成・`credentials.toml`・CI トークン・認証付き DuckDB クエリ
- [読む](/ja/guides/reading) — DuckDB・JavaScript・Data Package のツール・テーブルプロファイル
- [依存関係](/ja/guides/upstreams) — SemVer 範囲・`fdl-lock.json`・`fdl install --frozen`・`fdl update`
- [バージョン](/ja/guides/versions) — 自動 SemVer・`fdl diff`・`fdl restore`・`fdl host expire`・`fdl host repair`
- [ジオメトリ列とファイルを参照する列](/ja/guides/geometry-and-assets) — Iceberg v3 ジオメトリ列と行参照アセット
- [dbt のモデルを公開する](/ja/guides/dbt) — dbt で作った DuckLake の表を公開する
- [GitHub Pages で公開する](/ja/guides/github-pages) — GitHub Actions による日次自動公開
- [公開 URL と過去版を保ったまま移行する](/ja/guides/migrating-release-history) — 一覧に `fdl:version` がある場合
- [FDL 0.50.x からの移行](/ja/guides/migrating-from-v1) — データファイルをコピーせずに現在の配置へ移行する

### 仕様・リファレンス
- [仕様](/ja/spec/layout) — ファイルレイアウト・メタデータ正規化・依存関係・認証情報の仕様
- [コマンド](/ja/reference/cli) — 全 CLI コマンド・オプション・環境変数一覧
- [説明ファイルの JSON Schema](/ja/reference/descriptions) — 6 種類の v2 JSON Schema と検証手順
