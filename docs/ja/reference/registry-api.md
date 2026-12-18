---
title: Registry API
---

queria.io と静的レジストリは、[Data Catalog レシピ](https://datapackage.org/recipes/data-catalog/) に沿ってデータセット一覧とバージョン一覧を公開します。どちらも Data Package 2.0 の `datapackage.json` を使います。[Registry Protocol](/ja/spec/registry) に従い、用途に応じて取得先を選びます。

## GET /datapackage.json

閲覧と収集に使うデータセット一覧です。初回公開時に生成します。`resources` の各項目は一つのデータセットを表し、`name` は一覧内で一意の別名です。`path` が指すバージョン一覧は更新されるため、ここにハッシュやバージョンは記録しません。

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
      "name": "coffee-shop",
      "profile": "data-package",
      "format": "json",
      "path": "example/coffee_shop/datapackage.json",
      "fdl:handle": "example",
      "fdl:publisher": "https://registry.example.org/publishers/p42",
      "fdl:name": "coffee_shop"
    }
  ]
}
```

次のページがある場合は、トップレベルの `fdl:next` に同一オリジンの相対パスを指定します。循環参照やページをまたぐ重複はエラーです。

## GET /HANDLE/NAME/datapackage.json

名前で指定した場合は、データセット一覧を経由せず、バージョン一覧を直接取得します。`resources` の各項目が 1 リリースに対応します。以下のハッシュは例示用です。

```text
GET /example/coffee_shop/datapackage.json HTTP/1.1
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
      "path": "versions/1.0.0/datapackage.json",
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

`@example/coffee_shop@1.0.0` は次の手順で取得します。

1. バージョン一覧で `fdl:handle`（先頭の `@` を除く）、`fdl:name`、`fdl:version` が一致する項目を探します。
2. 公開者 ID（`fdl:publisher`）のオリジンとハッシュの形式を確認します。指定したバージョンが見つからない場合や、`fdl:withdrawn` が `true` の場合は停止します。
3. 一覧からの相対パスまたは HTTPS URL である `path` から[配布用の定義](/ja/spec/)を取得します。取得したバイト列の SHA-256 を `hash` と照合し、データセット名とバージョンを確認します。

`fdl:default` と `fdl:withdrawn` は省略可能な真偽値です。バージョンを省略した [DuckDB 接続](/ja/integrations/duckdb)では、`fdl:default` が `true` の有効なリリースを一つ選びます。固定 URL を直接開く場合や[ロックファイル](/ja/spec/lock)の参照を使う場合、どちらの一覧も不要です。

## レジストリ間の収集

管理者が許可した FDL 互換レジストリのデータセット一覧を全ページ取得し、各データセットのバージョン一覧を確認します。バージョンの追加や撤回ではルートの参照が変わらないため、データセット一覧に変更がなくても確認します。

両方の一覧で公開者 ID とデータセット名、ハンドルが一致することを確認します。配布用の定義、テーブルの参照先と読み取りを検証し、検索結果には公開元を明記します。収集した項目は自分の一覧に含めません。

撤回時はバージョン一覧に元のリリース情報を残し、`fdl:withdrawn` を `true` にします。収集側は元の情報と一致する撤回を確認すると検索結果から外します。一覧からの欠落や通信エラーだけでは削除しません。
