---
title: Static Database の設計
description: FDL が Apache Iceberg v3・Data Package 2.0・Parquet を組み合わせて、サーバーレスな Static Database とデータのパッケージ管理を実現する仕組みを説明します。
---

FDL は、分析用のデータセットを HTTP で配信できる静的ファイルとして公開します。読み手はカタログサーバーやデータベースプロセスを動かさずに、HTTP の `GET` リクエストと `Range` リクエストでテーブルを直接読み込みます。

## 2 つのオープン標準と 1 つの静的レイアウト

FDL は独自のバイナリ形式を作らず、既存のオープン標準の上にレイアウトを組み立てています。

- **[Apache Iceberg](https://iceberg.apache.org/) v3**: 各テーブルのスキーマ、不変のフィールド ID、Parquet ファイル一覧、削除ファイル（position deletes）を記録します。FDL は読み取り専用の Iceberg REST Catalog エンドポイントの応答を `rest/` 配下に静的 JSON ファイルとして事前に書き出すため、DuckDB などの Iceberg クライアントが HTTP 経由でそのまま接続できます。
- **[Data Package 2.0](https://datapackage.org/)**: バージョン一覧（`datapackage.json`）、コミット目録（`datapackage-<commit>.json`）、列の説明、ライセンス、多言語翻訳、エンティティ、リレーション、添付文書を記述します。
- **Apache Parquet**: テーブルの行データを格納します。変更がないデータファイルはバージョン間で共有し、重複してコピーしません。

```
                     ┌───────────────────────────────────────────┐
  公開者（CI / CLI）  │  fdl table add / check / publish          │
                     └─────────────────────┬─────────────────────┘
                                           │ S3 / R2 / GitHub Pages / フォルダ
                                           ▼
  ┌─────────────────────────────────────────────────────────────────────────┐
  │  静的ホスト（HTTPS + CDN）                                               │
  │                                                                         │
  │  datapackage.json          バージョン一覧（Data Package 2.0 Data Catalog）│
  │  datapackage-<commit>.json コミット目録（スキーマ・統計境界・文書）       │
  │  rest/                     静的な Iceberg REST エンドポイント            │
  │  catalog/<commit>/…        Apache Iceberg v3 テーブルメタデータ          │
  │  tables/…                  不変の Parquet データファイル（バージョン間共有）│
  │  assets/<sha256>           文書・ガイド・行から参照されるアセット         │
  │  profiles/<sha256>.json    テーブル要約と列統計                           │
  └──────────────┬──────────────────────────────────────────┬───────────────┘
                 │ Iceberg REST / iceberg_scan              │ HTTP GET + Range
                 ▼                                          ▼
     DuckDB / Spark / Iceberg リーダー       Python（Polars / PyArrow / Frictionless）
                                            JavaScript / ブラウザ（hyparquet）
```

コミット目録 `datapackage-<commit>.json` は `tables/` や `assets/` と同じホストのルートに配置します。これにより、標準の Data Package 2.0 ツールが相対パスを書き換えずにデータファイルと文書をそのまま読み込めます。

## DuckDB があってもなくても読める構成

利用環境によって使えるライブラリは異なります。FDL は同じ公開ファイルに対して 2 つの読み取り経路を用意しています。

1. **Iceberg リーダー（DuckDB・Spark・PyIceberg など）**: `<url>/rest`（最新）または `<url>/rest/<commit>`（固定バージョン）へ接続します。SQL による絞り込み、フィールド ID に基づくスキーマ変更の追跡、削除ファイルの適用、Iceberg v3 ジオメトリ列の読み取りに対応します。
2. **DuckDB を使わない軽量リーダー（Polars・PyArrow・Frictionless・ブラウザ・Cloudflare Workers）**: `datapackage.json` を取得し、有効なバージョンの `path` から `datapackage-<commit>.json` を開きます。`fdl:files[].lower` と `upper` の統計境界で対象外のファイルを除外し、必要な Parquet の行グループだけを HTTP Range リクエストで取得します。

削除ファイルを持つテーブルや列名を変更した履歴が残るテーブルでは、トップレベルの Data Package `path` を省略します。これにより、削除ファイルやフィールド ID を解釈しない単純な Parquet リーダーが誤った行や列を返す事態を防ぎます。具体的な読み取りコードは[読む](/ja/guides/reading)を参照してください。

## データの Git ではなく、データのパッケージマネージャ

データセットの公開と再利用は、ソースコードの分散ブランチ運用よりもソフトウェアのパッケージ管理に近い性質を持ちます。

- **ブランチとマージの代わりに自動 SemVer を使う**: `fdl publish` は新しいコミットを最新バージョンと比較し、メジャー・マイナー・パッチの番号を自動で決めます（`1.0.0` → `1.0.1` → `1.1.0` → `2.0.0`）。読み手はバージョン番号を見るだけで既存のクエリが壊れる変更かどうかを判断できます。
- **宣言的な依存関係とロックファイル**: `package.json` と `package-lock.json` と同様に、`datapackage.json` に上流データセットの SemVer 範囲（`^1.0.0`）を宣言し、`fdl-lock.json` に正確なバージョン番号・コミット ID・SHA-256 ハッシュを固定します。CI で `fdl lock --verify` を実行すればビルドの再現性を検証でき、`fdl run` が固定済みエンドポイントを環境変数としてビルドコマンドへ渡します。
- **不変スナップショットと CDN キャッシュ**: 公開したコミット目録・データファイル・アセット・Iceberg メタデータは不変（`Cache-Control: max-age=31536000, immutable`）として配信できます。公開時に書き換わるのは `datapackage.json` と最新向け `/rest` エンドポイントのみであるため、CDN キャッシュが安定して効きます。
- **差分確認と安全な巻き戻し**: `fdl status`・`fdl diff`・`fdl log` で変更内容を公開前に確認できます。誤ったバージョンを公開した場合は `fdl restore` で過去のコミット内容を新しいバージョン番号として再公開でき、公開履歴を書き換えません。

## 自己記述メタデータとカタログ描画の分離

データセットやテーブル・列の説明、ライセンス、エンティティ定義、リレーション、多言語翻訳は、ビルドスクリプトと同じ Git リポジトリ内のソースファイル（`datapackage.json`・`*.fdl.yml`・`*.fdl.md`）で管理します。

- `fdl check` が公開前にスキーマ検証、列名の照合、文書リンクの検証、テーブル間参照の整合性を確認します。
- `fdl export` は正規化した Data Package 2.0 JSON（または `datapackage.json` と `assets/<sha256>` の一式）を単体で出力します。データファイルを作る前でも `--meta-only` でメタデータだけを検証・出力できます。
- FDL 本体は正規化 JSON の生成までを担当し、HTML ページ生成を本体に抱え込みません。データカタログサイトやドキュメント生成ツールは、手元の `fdl export --out-dir` の出力と公開済み HTTPS ホストの両方を同じ読み取り処理で扱えます。

## 適用範囲と境界

FDL は、**静的ファイルとして配信する分析用データセットの公開・バージョン管理・メタデータ記述**に特化しています。

- **向いている用途**: バージョン付きオープンデータ、統計・マスタデータ、定期実行 ETL の成果物、他のデータセットに依存して生成する派生データセット、認証プロキシ越しに社内で共有する分析テーブル。
- **対象外の用途**: 高頻度の OLTP トランザクション、複数クライアントからの同時更新、ミリ秒未満のキー検索。静的ホスティング上でキー検索・全文検索・空間検索用の専用インデックスが必要な場合は、[static-db-builder](https://github.com/queria-io/static-db-builder) のような静的インデックス生成ツールと組み合わせて使います。
