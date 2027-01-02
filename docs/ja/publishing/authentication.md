---
title: プライベート公開と認証
description: 認証プロキシを通して配信する非公開 FDL データセットを、CLI・CI パイプライン・DuckDB から安全に読み取る手順を説明します。
---

FDL は、公開データセットでも非公開データセットでも同じ静的ファイルレイアウトを使います。アクセスを制限したい場合は、オブジェクトストレージのバケットを非公開のままにし、前段に認証プロキシやゲートウェイを置いて HTTP ヘッダーまたは Bearer トークンで読み手を認証します。

## 対応範囲

`fdl sql`、`fdl duckdb`、`fdl.connect()`、`fdl.attach_inputs(db)` から非公開の依存先を直接読めます。FDL CLI 0.56.1 以前で読む場合やオフラインで使う場合は [ローカルコピー](/ja/using/sql)を用意してください。[dbt の設定例](/ja/creating/ducklake)でも同じ認証設定を使います。

親パッケージには依存先の URL、版、ID が含まれます。内部向けの参照を含む親も非公開で運用してください。

## 非公開の注文データを集計する

例では `https://data.example.org/shop/` のパッケージに `main.sales` という表があり、売上額を `amount` 列に記録しています。プロジェクトと接続先 URL を確認してから、依存名 `shop` に対応する `FDL_DEP_SHOP_TOKEN` をシークレット管理機能から環境変数に設定してください。以下のコマンドはすべて同じ認証情報を使います。

```sh
fdl install https://data.example.org/shop/ --name shop
fdl install --frozen
echo 'SELECT sum(amount) FROM shop.main.sales' | fdl sql -
fdl duckdb -- -c "SELECT sum(amount) FROM shop.main.sales"
```

非公開の表を `fdl duckdb` で読む間だけ、FDL は `127.0.0.1` で接続を受け付けます。ローカル URL を知っている人はシェルの終了まで対象ファイルを読めるため、URL を共有しないでください。ローカル通信が制限される環境では `fdl sql` を使えます。

環境変数の代わりに、データセットのルート URL に一致する設定を下記の `credentials.toml` に書けます。[Python](/ja/using/python) でも同じ依存名と設定を使います。信頼できるプロジェクトと SQL だけを実行してください。

### 接続できない場合

- 401 や 403 が返ったら、依存名に対応する環境変数と権限を確認します。`FDL_TOKEN` は依存先に使われません。目録、Iceberg のメタデータ、データファイルすべてに読み取り権限が必要です。
- 配信元はパッケージ配下のファイルを直接配信し、バイト範囲のリクエストに対応する必要があります。Parquet の部分取得には `206 Partial Content` と正しい `Content-Range` を返してください。FDL はデータファイルのリダイレクトを拒否します。
- 接続後にトークンの期限が切れたら、認証情報を更新し、接続し直してください。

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
["https://data.example.org/shop/"]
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

- `FDL_TOKEN` は `--from <URL>` または `fdl mirror` の接続先に使います。依存先には送りません。
- `FDL_DEP_<NAME>_TOKEN` は依存名を大文字にして指定します。たとえば `sales_raw` には `FDL_DEP_SALES_RAW_TOKEN` を使います。

### GitHub Actions で非公開の依存先を検証する

```yaml
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - name: Install fdl
        run: pipx install 'fdl-cli==0.56.0'
      - name: 固定した依存先を検証する
        env:
          FDL_DEP_SALES_RAW_TOKEN: ${{ secrets.SALES_RAW_TOKEN }}
        run: fdl install --frozen
```

読み取り用と書き込み用の認証情報は分かれています。

- **HTTPS での読み取り**（`fdl install`・`fdl update`・`fdl log --from`・`fdl export --from`）は `FDL_DEP_<NAME>_TOKEN`・`FDL_TOKEN`・`credentials.toml` を使います。
- **`s3://` ストアへの書き込み**（`fdl push`・`fdl publish`・`fdl host expire`・`fdl host repair`）は AWS / S3 互換ストレージの環境変数（`AWS_ACCESS_KEY_ID`・`AWS_SECRET_ACCESS_KEY`・`AWS_ENDPOINT_URL`・`AWS_REGION`・`AWS_PROFILE`）を使います。

## DuckDB 単体で利用する場合

`fdl url --from URL` で取得した catalog を Iceberg の接続先にします。読み取り側でホストとパッケージのパスに限定した認証情報を設定します。DuckDB 単体では FDL の送信先の制限が適用されないので、リダイレクトのない配信元を使ってください。

## 組み込みの安全ルール

FDL はすべての HTTP 認証経路で次のルールを強制します（厳密な規則は[認証情報の仕様](/ja/spec/credentials)を参照してください）。

- **HTTPS 必須**: ローカル開発用の `localhost`・`127.0.0.1`・`[::1]` を除き、平文の `http://` には認証情報を送信しません。
- **パス境界の一致**: `https://data.example.org/a` の設定は `https://data.example.org/ab` には適用しません。
- **別オリジンへのリダイレクトで送信しない**: リダイレクト先のスキーム・ホスト・ポートが異なる場合、トークンとカスタムヘッダーを外します。
- **ファイル権限の確認**: Unix 環境で `credentials.toml` がグループや他ユーザーから読める状態になっていた場合、読み込みを拒否します。
- **標準出力への秘密情報漏洩を防止**: `fdl list --json` と `fdl url` は、`credentials.toml` 内の秘密情報を標準出力へ出力しません。
