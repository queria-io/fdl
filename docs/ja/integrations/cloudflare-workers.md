---
title: Cloudflare Workers
---

[Workers Static Assets](https://developers.cloudflare.com/workers/static-assets/) で閲覧画面を配信します。静的ファイルへの [Range リクエスト](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/)には `200 OK` でファイル全体が返ります。部分取得を使うには、バイト範囲を指定できる配信先にリリースを置きます。

## 閲覧画面からリリースを参照する

例の URL を[配布済みの目録](/ja/guides/share)に置き換えます。

```sh
fdl export --site --from https://data.example.org/coffee_shop/1.0.0/datapackage.json
```

Wrangler の `assets.directory` に出力した `site/` を指定します。データの配信先の CORS 設定で閲覧画面のオリジンを許可します。デプロイ後に画面で SQL を実行し、ブラウザーのネットワークパネルで Parquet への Range リクエストがデータの配信先に届き、`206 Partial Content` が返ることを確認します。
