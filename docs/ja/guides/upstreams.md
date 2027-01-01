---
title: 依存関係
description: 上流データセットへの依存関係を SemVer 範囲で宣言し、fdl-lock.json にバージョンを固定して再現可能なビルドを行います。
---

データセットは、パッケージマネージャーが `package.json` とロックファイルで依存関係を管理するのと同じように、ほかの公開済み FDL データセットに依存できます。

このガイドでは、[はじめての公開](/ja/getting-started)でバージョン `1.1.1` まで公開した `shop` を使います。`shop` で `fdl serve` を起動したまま、別のターミナルで空のフォルダを開きます。このページでは DuckDB 2.0 の CLI を使います。

Git の `user.name` を設定していない場合は、環境変数 `FDL_AUTHOR_NAME` に公開する名前を設定してください。

## 依存関係を宣言してロックする

店舗ごとの売上を集計するデータセットを作り、`shop` を SemVer 範囲付きで依存関係に追加します。

```sh
mkdir totals && cd totals
fdl init
fdl dep add shop http://localhost:8000/ --version "^1.0.0"
```

`fdl dep add` は `datapackage.json` を更新します。

```json
{
  "fdl:dependencies": {
    "shop": {
      "url": "http://localhost:8000/",
      "version": "^1.0.0"
    }
  }
}
```

同時に、解決したバージョン、コミット ID、目録パス、SHA-256 ハッシュ、REST カタログの URL を `fdl-lock.json` に書き込みます。

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/lock.json",
  "lockfileVersion": 1,
  "dependencies": {
    "shop": {
      "url": "http://localhost:8000/",
      "requested": "^1.0.0",
      "id": "0199a000-0000-7000-8000-000000000001",
      "version": "1.1.1",
      "commit": "01a2ab74-0000-7000-8000-000000000001",
      "path": "datapackage-01a2ab74-0000-7000-8000-000000000001.json",
      "hash": "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
      "catalog": "http://localhost:8000/rest/01a2ab74-0000-7000-8000-000000000001"
    }
  }
}
```

CI でもチームメンバーの手元でも同じ上流スナップショットからビルドできるよう、`fdl-lock.json` は `datapackage.json` と一緒に Git で管理します。

依存名は `[a-z_][a-z0-9_]*` に一致する必要があり、環境変数の衝突を防ぐため `_version`・`_manifest`・`_token` で終わる名前は使えません。

## ロックした入力でビルドを実行する

`fdl env` は `fdl-lock.json` をオフラインで読み込み、ロック済みの依存関係ごとの環境変数を出力します。

```sh
fdl env
```

```
FDL_DEP_SHOP=http://localhost:8000/rest/01a2ab74-0000-7000-8000-000000000001
FDL_DEP_SHOP_MANIFEST=http://localhost:8000/datapackage-01a2ab74-0000-7000-8000-000000000001.json
FDL_DEP_SHOP_VERSION=1.1.1
```

`fdl run -- <command>` を使うと、これらの環境変数をビルドスクリプト、DuckDB、dbt、Python ジョブに直接注入して実行できます。

```sh
fdl run -- sh -c '
  duckdb -c "
    INSTALL iceberg; LOAD iceberg;
    ATTACH '\''x'\'' AS shop (TYPE iceberg, ENDPOINT '\''$FDL_DEP_SHOP'\'',
      AUTHORIZATION_TYPE '\''none'\'', ACCESS_DELEGATION_MODE '\''none'\'', DEFAULT_SCHEMA '\''main'\'');
    COPY (SELECT store, sum(amount) AS total FROM shop.main.sales
          GROUP BY store ORDER BY store) TO '\''totals.csv'\'' (HEADER);
  "
'
cat totals.csv
fdl table add totals.csv
fdl commit -m "Build totals from shop 1.1.1"
```

`cat totals.csv` の出力です。

```csv
store,total
Shibuya,2700
Ueno,1750
```

最初のターミナルで Ctrl+C を押して `fdl serve` を停止します。

コミットの目録の `fdl:dependencies` に、各依存関係の `name`・`url`・`id`・`version`・`commit`・`hash` が記録されます。

## ロック済みバージョンを更新・検証する

- `fdl dep list` は、宣言した依存関係ごとのバージョン範囲とロック済みバージョンを一覧にします
- `fdl lock` は、未ロックまたは変更された宣言だけを解決します（既にロック済みのバージョンは勝手に上げません）
- `fdl lock --verify` は既存のロックを変更せず、宣言と公開先を検証します。ロックの欠落や不一致で CI を失敗させます。宣言を変更したら、手元で `fdl lock` を実行し、差分を確認してコミットします
- `fdl update`（または `fdl update shop`）は、宣言した SemVer 範囲に一致する最新の公開バージョンへロックを更新します
- `fdl dep remove shop` は、`datapackage.json` と `fdl-lock.json` の両方から依存関係を削除します

ロックファイルの更新だけでは `nothing to commit` になります。新しい上流バージョンは、次にデータや説明を変更したコミットで記録されます。

## ほかのデータセットの識別子定義を使う

テーブルのデータではなく、ほかのデータセットで定義した識別子（`entities`）だけを参照する場合は、`--definitions` を付けて登録します。

```sh
fdl dep add entities https://data.example.org/entities/ --version "^1.0.0" --definitions
```

`datapackage.json` の `fdl:definitions` と `fdl-lock.json` の `definitions` に書き込まれます。データと識別子定義の両方を使う場合は、両方に登録できます。

## 認証が必要な依存先

非公開の上流公開先には、依存ごとの環境変数または `~/.config/fdl/credentials.toml` で認証情報を渡します（[プライベート公開と認証](/ja/guides/authentication)・[認証情報の仕様](/ja/spec/credentials)）。

- CI やシェルでは `FDL_DEP_<NAME>_TOKEN`（例: `FDL_DEP_SHOP_TOKEN`）を設定します。`FDL_TOKEN` は `--from` で指定した公開先だけに送られ、依存先には転送されません
- または `~/.config/fdl/credentials.toml`（パーミッション `0600`）に、URL 単位の `token`・カスタム `headers`・`credential_process` を設定します
- トークンや秘密情報は `datapackage.json` や `fdl-lock.json` に書かないでください
