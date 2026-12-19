---
title: レジストリ API
---

queria.io と静的レジストリは、同じ HTTPS の[読み取り手順](/ja/spec/registry)を使います。配信済みの `main` が対象です。レビュー中のリリースは含みません。[公開方法](/ja/guides/registry)はレジストリごとに異なり、共通の書き込み API はありません。

| 操作 | 最初に取得するもの |
| --- | --- |
| カタログの閲覧・収集 | ルートのデータセット一覧 |
| `fdl install example/coffee_shop@1.0.0` | `example/coffee_shop` のバージョン一覧 |
| 通常の `fdl update` | 更新対象ごとに記録した取得元のバージョン一覧 |
| 固定 URL やロック済みの参照から読み取る | リリースの目録。どちらの一覧も取得しません。 |

両方の一覧は Data Package 2.0 の [Data Catalog レシピ](https://datapackage.org/recipes/data-catalog/) に従います。UTF-8 の JSON を使い、重複キーは拒否します。

## GET /datapackage.json

`resources` の各項目は通常、同じオリジンのバージョン一覧を指します。`name` は一覧内で一意の識別名です。データセットの識別には `fdl:handle` と `fdl:name` を使います。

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
      "hash": "sha256:fa3060a1e212c091b390662bd03855867149bf5dfae060847341b2f33710f949",
      "fdl:handle": "example",
      "fdl:publisher": "https://registry.example.org/publishers/p42",
      "fdl:name": "coffee_shop"
    }
  ]
}
```

各 `hash` は、HTTP の圧縮を解いた後、JSON を解析する前のバイト列から計算します。`sha256:` に小文字の 16 進数 64 桁を続けます。上の値は、次のバージョン一覧の空白と末尾の改行（LF）も含めて計算しています。

大きな一覧は、同一オリジンの子カタログに分割できます。子カタログへの参照には `name`、`profile`（`data-package`）、`format`（`json`）、`path`、`hash` だけを指定します。`fdl:handle`、`fdl:name`、`fdl:publisher` がすべてなければ子カタログです。3 項目の一部だけを持つ参照、循環参照、重複はエラーです。

## GET /HANDLE/NAME/datapackage.json

名前で取得するときはルートを経由しません。`example/coffee_shop` と `example/coffee_shop@1.0.0` はどちらも次の URL を使います。`@1.0.0` は URL に含めません。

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
      "hash": "sha256:132edecaa71fdbdcbbe10569ca2b22478dbb33620ef236d36d975a789e5a3e07",
      "fdl:handle": "example",
      "fdl:publisher": "https://registry.example.org/publishers/p42",
      "fdl:name": "coffee_shop",
      "fdl:version": "1.0.0",
      "fdl:default": true
    }
  ]
}
```

一覧の全項目でハンドルとデータセット名が URL と一致し、同じ公開者 ID を持つことを確認します。`fdl:publisher` はレジストリのオリジンに属する恒久 ID です。バージョンの重複はエラーです。

- `@1.0.0` を指定した場合は `fdl:version` が完全に一致する項目を選びます。
- バージョンを省略したインストール、[通常の更新](/ja/reference/cli#fdl-update)、[DuckDB からの直接接続](/ja/integrations/duckdb)では、公開中で `fdl:default` が `true` の項目を一つ選びます。

`fdl:default` と `fdl:withdrawn` は省略すると `false` です。該当する項目が一つに決まらない場合や、撤回済み（`fdl:withdrawn` が `true`）の場合は停止します。別のバージョンやレジストリには切り替えません。

## リリースの取得

選んだ項目の `path` をバージョン一覧の URL を基準に解決します。次は相対パスの例です。配信先が別の HTTPS URL なら、その URL を使います。

```text
GET /example/coffee_shop/versions/1.0.0/datapackage.json HTTP/1.1
Host: registry.example.org
```

認証情報を含む URL や署名付き URL は拒否します。別の配信元にレジストリの認証情報を送りません。

取得した[リリースの目録](/ja/spec/)のハッシュ、名前、バージョンを一覧と照合します。上の例の `hash` は[サンプルの目録](/examples/coffee_shop/1.0.0/datapackage.json)から計算した値です。インストール時はすべての依存先を検証してから、公開者 ID、名前、バージョン、解決済み URL、ハッシュを [datapackage.lock](/ja/spec/lock) に記録します。

## レジストリ間の収集

管理者が許可したレジストリのルートから参照をたどります。初回はすべての参照を検証します。次回からは同じ項目の解決済み URL、種別、識別情報、ハッシュがすべて前回と一致し、検証済みの記録が残っていれば、その項目と配下の結果を再利用できます。

新規・変更分は一覧間の識別情報、ハッシュ、リリースの読み取りを確認します。検証後に検索索引と同期状態を一緒に更新します。失敗したら前回の状態を保ち、ルートから再試行します。検索結果に公開元を示し、収集した項目は自分の配布一覧に含めません。

公開元は追加・撤回・既定の変更時にバージョン一覧を更新し、子からルートまでハッシュを再計算します。検証後に[配信内容をまとめて切り替えます](/ja/spec/registry)。撤回時は元の識別情報、パス、ハッシュを残して `fdl:withdrawn` を `true` にします。収集側はこれらが一致する撤回だけを反映し、一覧からの欠落や通信エラーだけでは削除しません。
