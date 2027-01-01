---
title: プライベート公開と認証
description: 認証プロキシを通して配信する非公開 FDL データセットを、CLI・CI パイプライン・DuckDB から安全に読み取る手順を説明します。
---

FDL は、公開データセットでも非公開データセットでも同じ静的ファイルレイアウトを使います。アクセスを制限したい場合は、オブジェクトストレージのバケットを非公開のままにし、前段に認証プロキシやゲートウェイを置いて HTTP ヘッダーまたは Bearer トークンで読み手を認証します。

## 非公開データセットの構成

ストレージバケットへの匿名アクセスを無効にしたうえで、リクエストを検証してからバケットへ中継する HTTPS ゲートウェイを配置します。

- Cloudflare R2 や S3 の前段に **Cloudflare Access / Workers** を置く構成
- OAuth 2.0 / OIDC の JWT Bearer トークンを検証する **API Gateway / CloudFront**
- 社内 SSO トークンや API キーを検証する **リバースプロキシ（Nginx / Envoy / Caddy）**

FDL は `datapackage.json`・`datapackage-<commit>.json`・`fdl-lock.json` に認証情報を一切書き込まないため、公開ファイルを書き換えずに環境間で同じレイアウトを運用できます。

## 手元での認証設定（`credentials.toml`）

Unix 環境では所有者だけが読み書きできる権限（`0600`）で `~/.config/fdl/credentials.toml` を作成します。

```sh
mkdir -p ~/.config/fdl
touch ~/.config/fdl/credentials.toml
chmod 600 ~/.config/fdl/credentials.toml
```

FDL はオリジン（スキーム・ホスト・ポート）の完全一致と、`/` 区切りでのパス前方一致で設定を選びます。複数一致する場合はパスが最も長い設定が適用されます。

### 1. Bearer トークン

`Authorization: Bearer <token>` を受け付けるホスト（API トークンや OAuth 2.0 / OIDC アクセストークン）には `token` を設定します。

```toml
["https://data.acme.internal/"]
token = "eyJhbGciOi..."
```

### 2. カスタム HTTP ヘッダー（Cloudflare Access・API キー）

固有の HTTP ヘッダーを求めるゲートウェイには `headers` を設定します。

```toml
["https://datasets.acme.internal/finance/"]
headers = { "CF-Access-Client-Id" = "xxxx.access", "CF-Access-Client-Secret" = "yyyy" }
```

### 3. 外部コマンドによる動的トークン取得（`credential_process`）

静的トークンをディスクへ保存せず社内 SSO の CLI と連携したい場合は、`credential_process` にコマンド配列を設定します。FDL はコマンドを実行し、標準出力の前後空白を除いた文字列を `Authorization: Bearer <出力>` として送信します。

```toml
["https://sso-data.acme.internal/"]
credential_process = ["acme-auth", "print-token", "--audience", "fdl"]
```

認証情報ファイルの場所を変えたい場合は環境変数 `FDL_CREDENTIALS_FILE` で指定します。

## CI パイプラインでの認証

`credentials.toml` を Git にコミットしたり、トークンを `datapackage.json` や `fdl-lock.json` に書いたりしてはいけません。CI のシークレットから環境変数として渡します。

- **`FDL_TOKEN`**: `--from <URL>` で指定したホスト（`fdl log`・`fdl url`・`fdl diff`・`fdl export`）にだけ送信されます。依存先のホストへは送信されません。
- **`FDL_DEP_<NAME>_TOKEN`**: `datapackage.json` で宣言した特定の依存関係または定義 `<name>`（大文字）にだけ送信されます。依存名は `[a-z_][a-z0-9_]*` に一致する必要があり、`sales_raw` という名前の依存関係には `FDL_DEP_SALES_RAW_TOKEN` を設定します。

### GitHub Actions で非公開の依存データセットを検証・ビルドする例

リポジトリ変数 `FDL_REF` には、`fdl config migrate` を含む、確認済みの `queria-io/fdl` のコミット SHA を省略せず指定します。

```yaml
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - name: Install fdl
        env:
          FDL_REF: ${{ vars.FDL_REF }}
        run: pipx install "git+https://github.com/queria-io/fdl.git@${FDL_REF:?set FDL_REF}"
      - name: 依存データセットのロックを検証してビルドする
        env:
          FDL_DEP_SALES_RAW_TOKEN: ${{ secrets.SALES_RAW_TOKEN }}
        run: |
          fdl lock --verify
          fdl run -- python build.py
      - name: 非公開 R2 バケットへ公開する
        env:
          AWS_ACCESS_KEY_ID: ${{ secrets.R2_ACCESS_KEY_ID }}
          AWS_SECRET_ACCESS_KEY: ${{ secrets.R2_SECRET_ACCESS_KEY }}
          AWS_ENDPOINT_URL: https://${{ secrets.CF_ACCOUNT_ID }}.r2.cloudflarestorage.com
          AWS_REGION: auto
          FDL_AUTHOR_NAME: github-actions
        run: |
          fdl host add s3://example-bucket/shop/ --url https://data.example.org/shop/ --name production
          fdl publish --to production -m "定期更新"
```

読み取り用と書き込み用の認証情報は分かれています。

- **HTTPS での読み取り**（`fdl lock`・`fdl update`・`fdl log --from`・`fdl export --from`）は `FDL_DEP_<NAME>_TOKEN`・`FDL_TOKEN`・`credentials.toml` を使います。
- **`s3://` ストアへの書き込み**（`fdl push`・`fdl publish`・`fdl expire`・`fdl repair`）は AWS / S3 互換ストレージの環境変数（`AWS_ACCESS_KEY_ID`・`AWS_SECRET_ACCESS_KEY`・`AWS_ENDPOINT_URL`・`AWS_REGION`・`AWS_PROFILE`）を使います。

## DuckDB から非公開ホストへ問い合わせる

認証が必要なホストに対して `fdl url --sql --from <url>` を実行します。

```sh
FDL_TOKEN="$MY_TOKEN" fdl url --sql --from https://data.acme.internal/shop/
```

FDL はトークンの生の値を標準出力へ出さず、カタログだけでなくメタデータや Parquet ファイルの取得にも認証が付くように、対象ホストの URL を `SCOPE` にした DuckDB の `TYPE http` シークレットテンプレートを出力します。

```sql
CREATE SECRET fdl_auth (TYPE http, BEARER_TOKEN '<FDL_TOKEN>', SCOPE 'https://data.acme.internal/shop/');
ATTACH 'x' AS "shop" (TYPE iceberg, ENDPOINT 'https://data.acme.internal/shop/rest', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
```

独自ヘッダーで認証するホストでは、`BEARER_TOKEN` の代わりに `EXTRA_HTTP_HEADERS MAP {'X-API-Key': '<X-API-Key>'}` が出力されます。

DuckDB セッション内で `<FDL_TOKEN>`（または独自ヘッダーのプレースホルダー）を実際の値に置き換えて実行すると、非公開の Iceberg テーブルへ問い合わせできます。

## 組み込みの安全ルール

FDL はすべての HTTP 認証経路で次のルールを強制します（厳密な規則は[認証情報の仕様](/ja/spec/credentials)を参照してください）。

- **HTTPS 必須**: ローカル開発用の `localhost`・`127.0.0.1`・`[::1]` を除き、平文の `http://` には認証情報を送信しません。
- **パス境界の一致**: `https://data.example.org/a` の設定は `https://data.example.org/ab` には適用しません。
- **別オリジンへのリダイレクトで送信しない**: リダイレクト先のスキーム・ホスト・ポートが異なる場合、トークンとカスタムヘッダーを外します。
- **ファイル権限の確認**: Unix 環境で `credentials.toml` がグループや他ユーザーから読める状態になっていた場合、読み込みを拒否します。
- **標準出力への秘密情報漏洩を防止**: `fdl env` と `fdl url --sql` は、`credentials.toml` 内の秘密情報を標準出力へ出力しません。
