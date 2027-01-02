---
title: 環境変数
description: FDL が読み取る設定と子プロセスに渡すパス、依存先 URL。
---

FDL を起動するプロセスで設定します。認証情報はパッケージやロックファイルに含めず、[認証情報の適用範囲](/ja/spec/credentials)を確認してください。

## CLI の設定

| 変数 | 用途 |
| --- | --- |
| `AWS_ACCESS_KEY_ID`・`AWS_SECRET_ACCESS_KEY`・`AWS_SESSION_TOKEN` | `s3://` のストアの認証情報 |
| `AWS_PROFILE`・`AWS_CONFIG_FILE`・`AWS_SHARED_CREDENTIALS_FILE` | `AWS_ACCESS_KEY_ID` を設定しないときに認証情報を読む AWS の設定 |
| `AWS_REGION` | ストアのリージョン。Cloudflare R2 では `auto` |
| `AWS_ENDPOINT_URL` | Amazon S3 以外のプロバイダーの S3 API のエンドポイント。バケットとプレフィックスは含めません |
| `FDL_AUTHOR_NAME`・`FDL_AUTHOR_EMAIL` | コミットに記録する作者。名前は指定が無ければ Git の `user.name` を使います。アドレスは指定したときだけ記録します |
| `FDL_REGISTRY` | `OWNER/DATASET` を解決する基点の URL です。既定は Queria です。`--registry` を優先します。URL 直指定と既存の依存には影響しません |
| `FDL_TOKEN` | `--from` または `fdl mirror` で指定した公開先だけに送る Bearer トークン（依存先には送りません） |
| `FDL_DEP_<NAME>_TOKEN` | 特定の依存関係 `<name>` に送る Bearer トークン（大文字） |
| `FDL_CREDENTIALS_FILE` | HTTP 認証情報ファイルのパス（既定は `~/.config/fdl/credentials.toml`、Unix ではパーミッション `0600`） |
| `FDL_WRITER_ID` | 書き込みロックに記録する実行元。`GITHUB_RUN_ID` があれば既定は `run-` とその ID、なければ OS 名 |
| `FDL_SCAN_MEMORY_MIB` | 走査に使う DuckDB のメモリ予算（MiB）。128 以上で 9 桁以内の整数 |
| `FDL_SCAN_TEMP_DIR` | S3 公開先の DuckLake を走査するとき、一時コピーを作る既存の親ディレクトリ |

## fdl run が渡す変数

| 変数 | 子プロセスに渡す値 |
| --- | --- |
| `FDL_WORKING` | DuckLake カタログの絶対パス（既定は `.fdl/metadata.db`） |
| `FDL_DATA_PATH` | 末尾に `/` が付いたデータディレクトリの絶対パス（既定は `tables/`） |
| `FDL_DEP_<NAME>` | `<url>rest/<commit>`。表のないパッケージにはカタログが存在しない場合があります |
| `FDL_DEP_<NAME>_MANIFEST` | `<url>datapackage-<commit>.json` |
| `FDL_DEP_<NAME>_VERSION` | 固定したバージョン |

`fdl config ducklake` の指定を優先します。FDL が必要なディレクトリを作成し、子プロセスがカタログを作成します。`<NAME>` は依存名の大文字表記です。親の `FDL_DEP_*` は明示済みの `FDL_DEP_<NAME>_TOKEN` を除いて引き継ぎません。通常の親環境は継承するので、信頼できるコマンドを指定してください。認証ストアは読みません。[ビルド例](/ja/using/install)

形式 1 のロックでは記録済みの目録パスを使います。形式 2 ではオフラインで現行のパスを組み立てます。旧形式の `commits/<id>.json` を使う場合は `fdl url VERSION --from URL` で一覧から実際の URL を取得してください。
