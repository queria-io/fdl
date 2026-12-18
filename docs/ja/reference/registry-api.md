---
title: Registry API
---

queria.io と静的レジストリは、[Data Catalog レシピ](https://datapackage.org/recipes/data-catalog/) に沿ってデータセット一覧とバージョン一覧を公開します。どちらも Data Package 2.0 の `datapackage.json` を使います。[Registry Protocol](/ja/spec/registry) に従い、用途に応じて取得先を選びます。

## GET /datapackage.json

閲覧や収集に使うデータセット一覧です。初回公開時に生成します。通常は各項目の `path` がデータセットのバージョン一覧を直接指します。`name` は一覧内で一意の別名です。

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
      "hash": "sha256:1cd506d842c3e5c834dbe08503045aca3077910fa91edc80cf09e6b5a2a76abe",
      "fdl:handle": "example",
      "fdl:publisher": "https://registry.example.org/publishers/p42",
      "fdl:name": "coffee_shop"
    }
  ]
}
```

すべての参照に `hash` が必要です。参照先の JSON を受け取ったままのバイト列で SHA-256 を計算し、先頭に `sha256:` を付けます。上の値は、次のバージョン一覧の末尾の改行（LF）まで含めて計算しています。

大きな一覧は、同一オリジンの子カタログに分割できます。子カタログへの参照には `name`、`profile`（`data-package`）、`format`（`json`）、`path`、`hash` だけを指定します。`fdl:handle`、`fdl:name`、`fdl:publisher` がすべてなければ子カタログです。3 項目の一部だけを持つ参照、循環参照、重複はエラーです。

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

管理者が許可した FDL 互換レジストリのルートから、初回はすべての参照をたどってハッシュを検証します。次回からはルートを読み直し、同じ項目の解決後の URL、識別情報、ハッシュがすべて前回の検証結果と一致すれば、その参照先と配下の検証結果を再利用できます。変化した参照は再取得し、ハッシュが一致しなければ更新を反映しません。

バージョンの追加や撤回のたびに、公開元はバージョン一覧を更新し、親カタログを順にたどって各参照のハッシュを更新します。最後にルートを公開します。

両方の一覧で公開者 ID とデータセット名、ハンドルが一致することを確認します。配布用の定義、テーブルの参照先と読み取りを検証し、検索結果には公開元を明記します。収集した項目は自分の一覧に含めません。

撤回時はバージョン一覧に元のリリース情報を残し、`fdl:withdrawn` を `true` にします。収集側は元の情報と一致する撤回を確認すると検索結果から外します。一覧からの欠落や通信エラーだけでは削除しません。
