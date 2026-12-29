---
title: 認証情報
description: 記述子に秘密情報を書かずに、HTTP Bearer トークン、カスタムヘッダ、ローカル認証設定ファイルで非公開・エンタープライズ公開先を読む仕様。
---

FDL の公開先は、公開データでも非公開データでもまったく同じ静的ファイル配置を使います。非公開やエンタープライズの運用では、静的ストレージの手前に認証プロキシやゲートウェイ（Cloudflare Access、API Gateway、OAuth 2.0 / OIDC トークンを検証するリバースプロキシなど）を置きます。

## 記述子からの秘密情報の分離

認証情報は、`datapackage.json`、`datapackage-<commit>.json`、`fdl-lock.json`、その他いかなる公開ファイルにも**絶対に書いてはいけません**。データセット URL に `user:pass@`、クエリ文字列、フラグメントを含めることも禁止します。

## 対応する認証方式

FDL 2.0 は、リモートデータセットを読み取るコマンド（`fdl lock`、`fdl update`、`fdl log --from`、`fdl url --from`、`fdl diff --from`、`fdl export --from`）で標準の HTTP 認証に対応します。

1. **Bearer トークン**：`Authorization: Bearer <token>` を送信します。Iceberg REST カタログクライアント（DuckDB の `TYPE iceberg` シークレットなど）や OAuth 2.0 / OIDC アクセストークンとそのまま連携できます。
2. **カスタム HTTP ヘッダ**：`CF-Access-Client-Id` / `CF-Access-Client-Secret` や `X-API-Key` など、任意のヘッダを送信します。
3. **外部コマンド取得（`credential_process`）**：ローカルコマンドを実行して標準出力から短命トークンを取得します。固定トークンをディスクに保存せず、社内 SSO CLI と連携できます。

## 認証情報の設定と優先順位

FDL は対象 URL に対する認証情報を、次の順序で解決します（最初に一致したものを採用します）。

1. **依存名ごとの環境変数**（名前付き依存 `<name>` を扱う場合）：
   - `FDL_DEP_<NAME>_TOKEN`：その依存用の Bearer トークン
2. **共通の環境変数**（`--from <URL>` や単一公開先コマンド用）：
   - `FDL_TOKEN`：Bearer トークン
3. **ローカル認証設定ファイル**：
   - 既定のパス：`~/.config/fdl/credentials.toml`（`FDL_CREDENTIALS_FILE` で変更できます）。
   - Unix 環境では、グループまたは他ユーザーに読み取り権限がある場合、警告または読み込み拒否を行います（推奨パーミッションは `0600` です）。
   - エントリは URL プレフィックスをキーとし、**最長一致するプレフィックス**を適用します。

```toml
["https://data.acme.internal/"]
token = "eyJhbGciOi..."

["https://cf-protected.acme.internal/"]
headers = { "CF-Access-Client-Id" = "...", "CF-Access-Client-Secret" = "..." }

["https://sso.acme.internal/"]
credential_process = ["acme-auth", "print-token"]
```

## 安全な CLI 出力

接続用 SQL や環境変数を出力するコマンド（`fdl url --sql`、`fdl env`）は、`credentials.toml` の生トークンを標準出力へ漏らしてはいけません。

- 公開ホストでは、`fdl url --sql` は `AUTHORIZATION_TYPE 'none'` を出力します。
- 認証が必要なホストでは、`fdl url --sql` は生トークンではなくシークレット参照やプレースホルダーを含むテンプレートを出力します。
- `fdl run` は、明示的に設定された場合のみ子プロセスの環境へ認証情報を渡します。

## OAuth 2.0 / OIDC（`fdl login`）への前方互換性

`credentials.toml` の形式は、将来の FDL 2.x での対話型 SSO（OIDC Discovery と RFC 9728 Protected Resource Metadata を使った OAuth 2.0 PKCE / Device Flow による `fdl login <URL>`）、OAuth 2.0 Client Credentials、CI の OIDC ワークロード連携に備えて、任意の予約フィールド（`refresh_token`・`expires_at`・`issuer`・`client_id`）を受け入れます。現在標準の Bearer トークンを検証する公開先であれば、ファイル配置を変えずにこれらの方式へ対応できます。
