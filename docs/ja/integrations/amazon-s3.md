---
title: Amazon S3
---

Amazon S3 にリリースを置くと、利用者は `datapackage.json` の HTTPS URL でデータセットを取得できます。ここでは `coffee_shop` のバージョン `1.0.0` を公開します。

## リリースを配置する

[配布先を決める](/ja/guides/share)ときに、利用者がアクセスする URL を確認します。以下の例では、[S3 のバケット名とリージョン](https://docs.aws.amazon.com/AmazonS3/latest/userguide/VirtualHosting.html)を `example-bucket` と `us-west-2` にしています。実際の配信先に置き換えてください。

```text
coffee_shop/
├── latest
└── versions/1.0.0/
    ├── datapackage.json
    ├── profiles/  # 統計を含む場合
    └── tables/
```

1. 配信先に合わせて Iceberg の参照先を確定し、変更したメタデータの `hash` と、記載があれば `bytes` を再計算します。CDN を使う場合は CDN の URL にそろえます。
2. `tables/`、`profiles/`、添付ファイルなどリリースに含むファイルを転送し、利用者の権限で読めることを確認します。最後にバージョン配下の `datapackage.json` を上書き禁止で作成します。
3. 既定にする場合は、[配布開始時の条件](/ja/spec/storage)が保たれているときだけ `coffee_shop/latest` に `versions/1.0.0/datapackage.json` を記録します。

配布先の読み取り権限は別途設定します。新しい版は別のパスに置き、利用中の旧版は参照先のファイルも含めて残します。

## プロジェクトから取得する

空のディレクトリでバージョンを含む URL を指定し、[DuckDB UI](/ja/integrations/duckdb) を開きます。

```sh
fdl install https://example-bucket.s3.us-west-2.amazonaws.com/coffee_shop/versions/1.0.0/datapackage.json
fdl duckdb --ui
```

```sql
SELECT product, revenue FROM coffee_shop.main.sales ORDER BY revenue DESC;
```

URL で取得した版は固定されます。別の版に切り替えるには [`fdl update coffee_shop --from URL` の手順](/ja/guides/dependencies)を参照してください。

### DuckDB から直接開く場合

[FDL 拡張](/ja/integrations/duckdb)を読み込んだ DuckDB では、`fdl install` を省いて同じ URL に接続できます。`AS cafe` で付けた別名を SQL で使います。

```sql
ATTACH 'https://example-bucket.s3.us-west-2.amazonaws.com/coffee_shop/versions/1.0.0/datapackage.json' AS cafe (TYPE fdl);
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC;
```

## 別のサイトからブラウザーで読む

[静的サイト](/ja/guides/site)の閲覧画面とデータの配信元が異なる場合は、S3 コンソールの [Permissions → Cross-origin resource sharing (CORS)](https://docs.aws.amazon.com/AmazonS3/latest/userguide/enabling-cors-examples.html) で次のルールを追加します。`AllowedOrigins` は閲覧画面のオリジンに置き換えてください。

```json
[
  {
    "AllowedOrigins": ["https://app.example.org"],
    "AllowedMethods": ["GET", "HEAD"],
    "AllowedHeaders": ["Range"],
    "ExposeHeaders": ["Content-Range"]
  }
]
```

次のコマンドで、S3 のリリースを参照する画面を手元の `site/` に出力します。データは S3 に置いたままです。

```sh
fdl export --site --from https://example-bucket.s3.us-west-2.amazonaws.com/coffee_shop/versions/1.0.0/datapackage.json
```

公開後は、利用者がアクセスする Parquet ファイルの URL で[部分取得を確認](/ja/guides/share)します。S3 の [GetObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html) では、1 回のリクエストで指定できる範囲は一つです。
