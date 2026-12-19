---
title: Cloudflare R2
---

Cloudflare R2 にリリースを置くと、利用者は `datapackage.json` の URL でデータセットを取得できます。[Cloudflare Workers](/ja/integrations/cloudflare-workers) で閲覧画面を配信する場合も、ブラウザーは R2 から直接データを読みます。

## 公開用のバケットを用意する

公開してよいファイルだけを置くバケットを用意し、[カスタムドメイン](https://developers.cloudflare.com/r2/buckets/public-buckets/)を接続します。`r2.dev` は開発用です。以下の `data.example.org` は自分のドメインに置き換えてください。

## リリースを配置する

[リリースの配布手順](/ja/guides/share)に沿って、`coffee_shop` のバージョン `1.0.0` を配布します。次の例では、データファイルもバージョンごとに保存します。

```text
coffee_shop/
├── latest
└── versions/1.0.0/
    ├── datapackage.json
    ├── profiles/  # 統計を含む場合
    └── tables/
```

1. 配信先に合わせて Iceberg の参照先を確定し、変更したメタデータの `hash` と、記載があれば `bytes` を再計算します。
2. `tables/`、`profiles/`、添付ファイルなどリリースに含むファイルを転送し、利用者の権限で読めることを確認します。最後にバージョン配下の `datapackage.json` を上書き禁止で作成します。
3. 既定にする場合は、[配布開始時の条件](/ja/spec/storage)が保たれているときだけ `coffee_shop/latest` に `versions/1.0.0/datapackage.json` を記録します。

空のディレクトリでバージョンを含む URL を指定し、[DuckDB](/ja/integrations/duckdb) で `coffee_shop.main.sales` を開いて確認します。

```sh
fdl install https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
fdl duckdb --ui
```

## 別のサイトからデータを読む

閲覧画面と R2 の配信元が異なる場合は、R2 バケットの [Settings → CORS Policy](https://developers.cloudflare.com/r2/buckets/cors/) で `Add CORS policy` を選びます。JSON タブに次の設定を入力し、`AllowedOrigins` を閲覧画面のオリジンに置き換えて保存します。

```json
[
  {
    "AllowedOrigins": ["https://coffee-shop.example.workers.dev"],
    "AllowedMethods": ["GET", "HEAD"],
    "AllowedHeaders": ["Range"],
    "ExposeHeaders": ["Content-Range"]
  }
]
```

CORS はブラウザーからの読み取りを制御します。公開ファイルへの直接アクセスは制限しません。

次のコマンドで、配布済みのデータを参照する[閲覧画面](/ja/guides/site)を手元の `site/` に出力します。R2 へのアップロードは行いません。

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

画面を公開したら、ブラウザーでテーブルを開き、[ファイルの部分取得](/ja/guides/share)を確認します。CORS の変更が反映されない場合は、カスタムドメインのキャッシュを確認してください。

## 新しい版を配布する

新しい版は別のパスに配置し、閲覧画面も新しい目録の URL で出力し直します。旧版を使うプロジェクトがある間は、目録と参照先のファイルが[ライフサイクルルール](https://developers.cloudflare.com/r2/buckets/object-lifecycles/)で削除されないようにします。
