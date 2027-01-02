---
title: 認証情報
description: 記述子に秘密情報を書かずに、HTTP Bearer トークン、カスタムヘッダ、ローカル認証設定ファイルで非公開・エンタープライズ公開先を読む仕様。
---

FDL の公開先は、公開データでも非公開データでもまったく同じ静的ファイル配置を使います。非公開やエンタープライズの運用では、静的ストレージの手前に認証プロキシやゲートウェイ（Cloudflare Access、API Gateway、OAuth 2.0 / OIDC トークンを検証するリバースプロキシなど）を置きます。

## 記述子からの秘密情報の分離

認証情報は、`datapackage.json`、`datapackage-<commit>.json`、`fdl-lock.json`、その他いかなる公開ファイルにも**絶対に書いてはいけません**。データセット URL に `user:pass@`、クエリ文字列、フラグメントを含めることも禁止します。

## 対応する認証方式

FDL は、リモートデータセットを読み取るコマンド（`fdl install`、`fdl update`、`fdl log --from`、`fdl url --from`、`fdl diff --from`、`fdl export --from`、`fdl mirror`、`fdl sql`、Python API）で標準の HTTP 認証に対応します。

1. **Bearer トークン**：`Authorization: Bearer <token>` を送信します。Iceberg REST カタログクライアント（DuckDB の `TYPE http` シークレットなど）や OAuth 2.0 / OIDC アクセストークンとそのまま連携できます。
2. **カスタム HTTP ヘッダ**：`CF-Access-Client-Id` / `CF-Access-Client-Secret` や `X-API-Key` など、任意のヘッダを送信します。
3. **外部コマンド取得（`credential_process`）**：ローカルコマンドを実行して標準出力から短命トークンを取得します。固定トークンをディスクに保存せず、社内 SSO CLI と連携できます。

## 認証情報の設定と優先順位

FDL は対象 URL に対する認証情報を、次の順序で解決します（最初に一致したものを採用します）。

1. **依存名ごとの環境変数**（名前付き依存 `<name>` を扱う場合）：
   - `FDL_DEP_<NAME>_TOKEN`：その依存用の Bearer トークン
2. **共通の環境変数**（`--from <URL>` または `fdl mirror` 専用）：
   - `FDL_TOKEN`：読み取り時に `--from` または `fdl mirror` で指定した公開先だけに送る Bearer トークン。依存先（`dependencies`）には送りません。
3. **ローカル認証設定ファイル**：
   - 既定のパス：`~/.config/fdl/credentials.toml`（`FDL_CREDENTIALS_FILE` で変更できます）。
   - Unix 環境では、グループまたは他ユーザーに読み取り権限がある場合、読み込みを拒否します（推奨パーミッションは `0600` です）。
   - エントリは URL プレフィックスをキーとし、同じオリジン内で**最も長い一致パス**を適用します。

```toml
["https://data.acme.internal/"]
token = "eyJhbGciOi..."

["https://cf-protected.acme.internal/"]
headers = { "CF-Access-Client-Id" = "...", "CF-Access-Client-Secret" = "..." }

["https://sso.acme.internal/"]
credential_process = ["acme-auth", "print-token"]
```

## 認証情報の送り先

トークンや認証ヘッダが意図しない宛先へ漏れるのを防ぐため、FDL はすべての認証方式に次の規則を適用します。

- **オリジン完全一致と `/` 区切りのパス一致（`credentials.toml`）**：**スキーム**・**ホスト**（大文字小文字を区別しない）・**実効ポート**（`https` は `443`、`http` は `80`、または明示ポート）がすべて一致し、かつパスが `/` の区切りで一致したときだけ認証情報を送ります（設定パスの末尾 `/` を除いた文字列と完全一致するか、`<prefix>/` で始まる場合。ルート `/` は同じオリジンの全パスに一致します）。たとえば `https://data.example.org/a` の設定は `https://data.example.org/a/datapackage.json` には送りますが、`https://data.example.org/ab/datapackage.json` には送りません。複数一致する場合は、パスが最も長い設定を採用します。
- **別ホストへのリダイレクトには送らない**：HTTP リダイレクト先が別のホスト（または別のスキーム・ポート）である場合、Bearer トークンやカスタムヘッダは絶対に引き継ぎません。
- **`http://` には送らない（`localhost` を除く）**：平文の `http://` には認証情報を送りません。ローカル開発・検証用の `localhost`（ループバックの `127.0.0.1`・`[::1]` を含む）だけを例外とします。
- **`FDL_TOKEN` の適用範囲**：読み取り時に `FDL_TOKEN` は `--from <URL>` または `fdl mirror` で指定した公開先だけに送り、依存先（`dependencies`）には送りません。[ゲートウェイへの書き込み](/ja/publishing/hosts)では、選択したレジストリの配下にある指定データセットにだけ `x-amz-security-token` で送ります。依存先への認証には `FDL_DEP_<NAME>_TOKEN` または `credentials.toml` の一致エントリを使います。

## 安全な CLI 出力

`fdl url` と `fdl list --json` は認証情報を出力しません。

プロセスでの設定は[環境変数](/ja/reference/environment)を参照してください。

## 非公開の依存先への SQL 接続

`fdl sql`、`fdl.connect()`、`fdl.attach_inputs(db)` は、依存名に対応するトークンまたはデータセットのルート URL を含む認証設定を使います。FDL は接続時に固定した版の Iceberg メタデータを検証し、スキャン用のメタデータと削除ベクトルを一時的に保存します。DuckDB はその接続内で `iceberg_scan` を使う読み取り専用ビューを通じて表を参照します。

FDL は `fsspec` を通じて Parquet の必要なバイト範囲を取得します。対象は固定した版のメタデータが示すデータセット配下のファイルに限ります。データファイルのリダイレクトは拒否します。認証情報を他の SQL リクエストに使える共通の HTTP ヘッダーとして登録しません。[利用手順](/ja/publishing/authentication)

dbt は Python 接続で `fdl.attach_inputs(db)` を呼ぶ。別プロセスの DuckDB CLI は Python のファイルシステムを共有できないため、FDL が検証したファイルごとにランダムなローカル URL を発行する。配信元への認証と範囲取得はPython 接続の処理を再利用し、シェル終了時にローカル配信を停止する。公開形式は変えない。
