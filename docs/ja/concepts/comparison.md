---
title: 他ツールとの比較
description: FDL 2.0 と Git LFS・DVC・LakeFS・Hugging Face Datasets・DuckLake・マネージド Iceberg カタログの違いと使い分けを説明します。
---

FDL は、**サーバーを運用せずにバージョン付きの分析用データセットを静的ファイルとして公開する用途**に焦点を当てています。用途によっては他ツールのほうが適していたり、FDL と組み合わせて使えたりします。

## 比較一覧

| ツール | 読み取りにサーバーが必要か | 主なモデル | オープンなテーブル・カタログ形式 | 依存関係のロックファイル | HTTP 経由の直接 SQL（DuckDB） |
| --- | --- | --- | --- | --- | --- |
| **FDL 2.0** | 不要（静的 HTTP） | パッケージマネージャ（SemVer + ロックファイル） | Apache Iceberg v3 + Data Package 2.0 | あり（`fdl-lock.json`） | 可（静的 Iceberg REST / Parquet） |
| **Git LFS / DVC** | 不要（ストレージ） | Git に紐づくファイル管理 | 生ファイル | Git コミット経由 | 生ファイルを直接読む場合のみ |
| **LakeFS / Nessie** | 必要（カタログ / ゲートウェイ） | データレイク上の Git ブランチ運用 | Iceberg / Delta / Parquet | なし（ブランチ・タグ参照） | 可（カタログサーバー経由） |
| **Hugging Face Datasets** | プラットフォーム提供 | Git リポジトリ + ホスト型ビューア | Parquet（自動変換） | Git コミット SHA 経由 | 可（`hf://` / HTTP Parquet） |
| **DuckLake** | メタデータ DB（DuckDB / Postgres / SQLite） | トランザクション対応 SQL データレイク | DuckLake カタログ + Parquet | なし | 可（DuckDB の `ducklake` 拡張が必要） |
| **マネージド Iceberg カタログ**（Polaris・Unity・Glue） | 必要（REST カタログサーバー） | 複数書き手向けエンタープライズ・レイクハウス | Apache Iceberg | なし | 可（Iceberg REST サーバー経由） |

## ツールごとの違いと使い分け

### Git LFS・DVC との違い

Git LFS と DVC は大容量ファイルを Git コミットに紐づけて管理するツールであり、機械学習モデルや小規模チームのファイル管理に向いています。

- 読み手がファイル一覧やスキーマを知るには、Git リポジトリのクローンや DVC の導入が必要です。
- Apache Iceberg メタデータ、列の統計境界、Data Package 2.0 のカタログを出力する仕組みは持ちません。
- **Git LFS / DVC を選ぶ場面**: モデルの重みやアーカイブなど、コードのブランチと密接に結びつくバイナリファイルを管理したい場合。
- **FDL を選ぶ場面**: ビルド用リポジトリをクローンさせずに、外部利用者や後続パイプラインから HTTP 経由で表データとメタデータを直接参照させたい場合。

### LakeFS・Project Nessie との違い

LakeFS と Nessie は、複数チームが同時に書き込む大規模データレイクに Git のようなブランチ・ゼロコピー実験環境・アトミックなマージを提供します。

- オブジェクトストレージの前段でカタログサーバーやゲートウェイサーバーを常時運用する必要があります。
- **LakeFS / Nessie を選ぶ場面**: 多数のパイプラインが共有データレイクへ同時に書き込み、ブランチを切ってマージする運用が必要な場合。
- **FDL を選ぶ場面**: CI などの単一の公開者がスナップショットを作成し、多数の読み手が S3・R2・GitHub Pages からサーバーレスで読み取る運用にしたい場合。

### Hugging Face Datasets との違い

Hugging Face Datasets は、公開・限定公開データセットのホスティング、Web ビューア、Parquet への自動変換をプラットフォームとして提供します。

- ホスティング先が Hugging Face プラットフォームと Git リポジトリに結びついており、バージョン管理はスキーマ差分からの自動 SemVer ではなく Git コミットやタグで行います。
- **Hugging Face Datasets を選ぶ場面**: 機械学習コミュニティでの発見性やプラットフォーム上の共有機能を重視する場合。
- **FDL を選ぶ場面**: 独自ドメイン・自社の S3 / R2 バケット・CDN・GitHub Pages で配信したい場合、スキーマ差分に基づく自動 SemVer やデータセット間のロックファイル（`fdl-lock.json`）を使いたい場合、標準の Iceberg v3 と Data Package 2.0 カタログを配信したい場合。

### DuckLake（および FDL 0.x）との違い

[DuckLake](https://ducklake.select/) はレイクハウスのメタデータを SQL データベース（SQLite・DuckDB・PostgreSQL）に格納し、DuckDB からのトランザクション付き書き込みに強みがあります。FDL 0.x は DuckLake の SQLite カタログをそのまま公開する方式でした。

- DuckLake カタログを直接読むには DuckDB と `ducklake` 拡張が必要であり、Python や JavaScript の軽量リーダーや他の Iceberg クライアントからは読めません。
- FDL 2.0 は DuckLake と競合するのではなく、**DuckLake をビルド時の作業カタログとして組み合わせて使えます**。`fdl:ducklake` と `fdl ducklake fetch` で差分更新を行い、`fdl publish` で Apache Iceberg v3 と Data Package 2.0 として公開することで、DuckDB 以外のリーダーからも読み取れるようになります。手順は[DuckLake カタログの続きをビルドする](/ja/guides/publishing#ducklake-カタログの続きをビルドする)を参照してください。

### マネージド Iceberg REST カタログ（Apache Polaris・AWS Glue・Unity Catalog）との違い

マネージド Iceberg REST カタログは、細粒度のアクセス制御、一時認証情報の発行（credential vending）、複数エンジンからの同時 ACID コミット、バックグラウンドでのコンパクションを提供します。

- 常時稼働するカタログサービスの運用または課金が発生し、読み手ごとに対応する認証設定が必要です。
- **マネージド Iceberg カタログを選ぶ場面**: 複数のコンピュートエンジンが同時に書き込み、行・列レベルのアクセス制御を要する社内レイクハウスを運用する場合。
- **FDL を選ぶ場面**: 読み取り中心のスナップショットを外部利用者・オープンデータポータル・後続パイプラインへ配信し、CDN や既存の認証プロキシの後ろにある静的ファイルだけで Iceberg REST 互換の読み取りを提供したい場合。
