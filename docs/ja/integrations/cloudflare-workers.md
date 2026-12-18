---
title: Cloudflare Workers
---

[Workers Static Assets](https://developers.cloudflare.com/workers/static-assets/) で閲覧画面を配信します。静的ファイルへの [Range リクエスト](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/)には `200 OK` でファイル全体が返ります。部分取得を使うには、バイト範囲を指定できる配信先にリリースを置きます。

## 閲覧画面からリリースを参照する

例の URL を[配布済みの目録](/ja/guides/share)に置き換えます。

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

Wrangler の `assets.directory` に `site/` を指定し、データ配信先の CORS 設定で閲覧画面のオリジンを許可します。デプロイ後に画面で SQL を実行します。ブラウザーのネットワークパネルで、配信先への Parquet の Range リクエストに `206 Partial Content` が返ることを確認します。
