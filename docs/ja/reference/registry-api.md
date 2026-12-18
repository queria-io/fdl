---
title: Registry API
---

queria.io も静的レジストリも、ルートの `datapackage.json` から公開リリースを取得できます。公開時に自動生成するこの一覧は、Data Package 2.0 の [Data Catalog レシピ](https://datapackage.org/recipes/data-catalog/) に従います。初回公開まではファイルがありません。

## GET /datapackage.json

以下は [Registry Protocol](/ja/spec/registry) の応答例です。ハッシュは例示用です。

```text
GET /datapackage.json HTTP/1.1
Host: registry.example.org
```

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "profile": "data-package-catalog",
  "resources": [
    {
      "name": "coffee-shop-1",
      "profile": "data-package",
      "format": "json",
      "path": "example/coffee_shop/versions/1.0.0/datapackage.json",
      "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
      "fdl:handle": "example",
      "fdl:publisher": "https://registry.example.org/publishers/p42",
      "fdl:name": "coffee_shop",
      "fdl:version": "1.0.0",
      "fdl:default": true
    }
  ]
}
```

## リリースの取得

`resources` の各項目が 1 リリースに対応します。`name` は一覧内で一意の別名です。`@example/coffee_shop@1.0.0` を開くには次の手順を使います。

1. `fdl:handle`（先頭の `@` を除く）、`fdl:name`、`fdl:version` が一致する項目を探します。`fdl:publisher` は公開元のオリジンを含む恒久的な公開者 ID です。
2. `path` から[配布用の定義](/ja/spec/)を取得します。リリースごとに固定した HTTPS URL または一覧ファイルからの相対パスを使います。
3. 取得したバイト列の SHA-256 を `hash` と照合し、データセット名とバージョンを確認します。

`fdl:default` と `fdl:withdrawn` は省略可能な真偽値です。バージョンを省略した [DuckDB 接続](/ja/integrations/duckdb)では、`fdl:default` が `true` の有効なリリースを一つ選びます。指定したバージョンが見つからないときや撤回済みのときは、別のバージョンに切り替えずに失敗します。

## レジストリ間の収集

管理者が収集を許可した FDL 互換レジストリの一覧を直接参照します。公開者 ID のオリジン、配布用の定義、テーブルの参照先と読み取りを検証し、検索結果には公開元を明記します。収集した項目は自分の一覧に含めません。

撤回時は元のリリース情報を残し、`fdl:withdrawn` を `true` にします。収集側は元の情報と一致する撤回を確認すると検索結果から外します。一覧からの欠落や通信エラーだけでは削除しません。
