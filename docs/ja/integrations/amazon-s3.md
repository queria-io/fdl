---
title: Amazon S3
---

リリースごとに `coffee_shop/1.0.0/` のような専用のプレフィックスを用意します。[ファイルを配布する](/ja/guides/share)前に、利用者がアクセスする HTTPS のアドレスを決めます。CDN を経由する場合は、リリース内の参照先を CDN のアドレスに統一します。

## 公開リリースを読み取る

すでに公開しているリリースに合わせて、例の [S3 のバケット名とリージョン](https://docs.aws.amazon.com/AmazonS3/latest/userguide/VirtualHosting.html)を置き換えます。DuckDB で [FDL 拡張](/ja/integrations/duckdb)を読み込んでから次の SQL を実行します。

```sql
ATTACH 'https://example-bucket.s3.us-west-2.amazonaws.com/coffee_shop/1.0.0/datapackage.json' AS cafe (TYPE fdl);
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC;
```

コーヒーショップの例では Latte（15）と Espresso（12）が返ります。部分取得を確認するには、参照先の Parquet ファイルに対して [GetObject でバイト範囲を一つ指定](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html)します。CDN を使う場合も、利用者が実際にアクセスする URL で応答を確認します。
