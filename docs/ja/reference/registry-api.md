---
title: Registry API
---

`fdl publish @HANDLE/NAME` は、レジストリが管理するストレージに配布用ファイルを転送してから PUT を送ります。転送方法はサービスごとに異なります。

[プロトコル](/ja/spec/registry)の例には架空のレジストリを使います。ハッシュは実際の目録のバイト列から計算した SHA-256 に置き換えてください。リクエストと成功応答の本文には `application/json` を使います。

## PUT

認証後、配布用の `datapackage.json` の固定 URL とハッシュを送ります。レジストリは管理下の URL だけを受け付け、公開権限と配布物を検証し、公開者 ID を割り当ててカタログに掲載します。

```text
PUT /v1/datasets/example/coffee_shop/versions/1.0.0 HTTP/1.1
Host: registry.example.org
Authorization: Bearer <token>
Content-Type: application/json

{
  "descriptor": "https://registry.example.org/data/coffee_shop/versions/1.0.0/datapackage.json",
  "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
}
```

## GET

```text
GET /v1/datasets/example/coffee_shop/versions/1.0.0 HTTP/1.1
Host: registry.example.org
```

PUT と GET は成功時に同じ形式で登録情報を返します。

```json
{
  "publisher": "https://registry.example.org/publishers/p42",
  "name": "coffee_shop",
  "version": "1.0.0",
  "descriptor": "https://registry.example.org/data/coffee_shop/versions/1.0.0/datapackage.json",
  "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
}
```

## 公開リリースの一覧

```text
GET /v1/datasets HTTP/1.1
Host: registry.example.org
```

公開元の全公開リリースを `releases` に、撤回済みのリリースを `withdrawn` に入れます。どちらも各バージョンの取得結果に `handle` を加えた形式です。他のレジストリから収集した項目は含めません。

```json
{
  "releases": [
    {
      "handle": "example",
      "publisher": "https://registry.example.org/publishers/p42",
      "name": "coffee_shop",
      "version": "1.0.0",
      "descriptor": "https://registry.example.org/data/coffee_shop/versions/1.0.0/datapackage.json",
      "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
    }
  ],
  "withdrawn": []
}
```

管理者が収集を許可した FDL 互換レジストリだけを対象にします。バージョンを指定して公開元に照会し、検証した情報を公開元のオリジンとともに検索用に保存します。一覧にないだけでは撤回とみなしません。

## 既定のリリースの取得（任意）

[DuckDB からの接続](/ja/integrations/duckdb)でバージョンを省略するときに使います。具体的なバージョンを含む上記と同じ形式の情報を返します。取得できない場合はバージョンを明示してください。

```text
GET /v1/datasets/example/coffee_shop/default HTTP/1.1
Host: registry.example.org
```

## エラー

| HTTP | 意味 |
| --- | --- |
| 400 | 参照情報が不正、または検証に失敗 |
| 401 / 403 | 認証が必要、または権限不足 |
| 404 / 410 | 未登録、または撤回済み |
| 409 | 登録済みのバージョンと内容または URL が異なる |

タイムアウトしたら、同じ PUT を再試行するか、GET で登録を確認します。GET では URL とハッシュの両方が一致すれば登録成功です。
