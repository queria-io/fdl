---
title: Cloudflare Workers
---

[Workers Static Assets](https://developers.cloudflare.com/workers/static-assets/) で閲覧画面を配信し、データは [Cloudflare R2](/ja/integrations/cloudflare-r2) からブラウザーに直接読み込みます。SQL はブラウザーで実行するので、Worker のコードを書く必要はありません。

Static Assets は [Range リクエスト](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/)に対してもファイル全体を返します。Parquet ファイルの一部だけを取得できるように、この例ではデータと画面の配信先を分けます。

## 閲覧画面を出力する

[配布済みのリリース](/ja/guides/share)の `datapackage.json` を指定します。例の URL を、バージョンを固定した HTTPS URL に置き換えてください。

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

[`--from`](/ja/guides/site) を使うと、FDL は目録の URL とハッシュを記録し、閲覧画面を `site/` に出力します。データはコピーしません。新しい版に切り替えるときは、新しい URL で画面を出力し直してデプロイします。

## Wrangler で配信する

`site/` と同じ階層に `wrangler.jsonc` を作ります。`name` は自分の Worker 名に置き換えます。

```json
{
  "name": "coffee-shop",
  "compatibility_date": "2026-01-01",
  "assets": {
    "directory": "./site"
  }
}
```

データの配信元で、閲覧画面のオリジンから目録と参照先のファイルを読み取れるように [CORS を設定](/ja/integrations/cloudflare-r2)します。例えば、画面の URL が `https://coffee-shop.example.workers.dev/` なら、許可するオリジンは `https://coffee-shop.example.workers.dev` です。

Cloudflare にログインした状態で、`wrangler.jsonc` があるディレクトリから[デプロイ](https://developers.cloudflare.com/workers/static-assets/get-started/)します。

```sh
npx wrangler deploy
```

## 公開した画面で確認する

ブラウザーの開発者ツールでネットワークパネルを開き、公開した画面の SQL エディターで次のクエリを実行します。

```sql
SELECT product, revenue FROM main.sales ORDER BY revenue DESC;
```

売上テーブルの行が表示されることを確認します。Parquet ファイルの取得先はデータの配信元です。`Range` ヘッダーを付けたリクエストには `206 Partial Content` が返ります。[部分取得を個別に確認する方法](/ja/guides/share)もあります。
