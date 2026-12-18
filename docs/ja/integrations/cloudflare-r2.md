---
title: Cloudflare R2
---

R2 に公開リリースを置き、[静的な閲覧画面](/ja/guides/site)を別の場所で配信できます。公開専用のバケットを用意し、リリースを作る前に[カスタムドメイン](https://developers.cloudflare.com/r2/buckets/public-buckets/)を接続します。`r2.dev` は開発時に使います。

## リリースを読み取れるようにする

1. [HTTP での配布手順](/ja/guides/share)に従い、公開用の参照先にはカスタムドメインを使います。配布用の目録を転送してから `latest` を更新します。
2. 閲覧画面のオリジンが異なる場合は、[バケットの CORS](https://developers.cloudflare.com/r2/buckets/cors/) でそのオリジンと読み取りに必要なメソッドを許可し、`Content-Range` を公開します。
3. 例の URL を公開した目録の URL に置き換え、閲覧画面を生成します。

```sh
fdl export --site --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
```

リリースの利用中は、そのバージョンのファイルをすべて残します。自動削除を有効にする前に、バケットのライフサイクルルールを確認してください。
