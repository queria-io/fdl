---
title: Cloudflare R2
---

R2 に公開リリースを置き、[静的な閲覧画面](/ja/guides/site)を別の場所で配信できます。公開専用のバケットを用意し、リリースを作る前に[カスタムドメイン](https://developers.cloudflare.com/r2/buckets/public-buckets/)を接続します。`r2.dev` は開発時に使います。

## リリースを読み取れるようにする

1. [HTTP での配布手順](/ja/guides/share)に従い、公開用の参照先にはカスタムドメインを使います。目録は最後に転送します。
2. 閲覧画面のオリジンが異なる場合は、[バケットの CORS](https://developers.cloudflare.com/r2/buckets/cors/) でそのオリジンと読み取りに必要なメソッドを許可し、`Content-Range` を公開します。
3. 例の URL を公開した目録の URL に置き換え、閲覧画面を生成します。

```sh
fdl export --site --from https://data.example.org/coffee_shop/1.0.0/datapackage.json
```

利用者が参照している間は、バージョン配下のファイルをすべて保持します。自動削除を有効にする前に、バケットのライフサイクルルールを確認してください。
