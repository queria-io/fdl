---
title: Registry API
---

この API で登録する単位は 1 リリースです。[Queria のカタログ同期](/ja/integrations/queria)はサービスごとの追加機能です。以下の PUT に `catalog.jsonld` を送ることはできません。

[プロトコル](/ja/spec/registry)の例には架空のレジストリを使います。ハッシュは実際の目録のバイト列から計算した SHA-256 に置き換えてください。リクエストと成功応答の本文には `application/json` を使います。

## PUT

レジストリで認証し、参照情報を送ります。公開者 ID はレジストリが割り当てます。

```text
PUT /v1/datasets/example/coffee_shop/versions/1.0.0 HTTP/1.1
Host: registry.example.org
Authorization: Bearer <token>
Content-Type: application/json

{
  "descriptor": "https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json",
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
  "descriptor": "https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json",
  "hash": "sha256:0000000000000000000000000000000000000000000000000000000000000000"
}
```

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
