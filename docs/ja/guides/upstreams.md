---
title: 依存関係
description: 上流データセットへの依存関係を SemVer 範囲で宣言し、fdl-lock.json にバージョンを固定して再現可能なビルドを行います。
---

データセットは、パッケージマネージャーが `package.json` とロックファイルで依存関係を管理するのと同じように、ほかの公開済み FDL データセットに依存できます。

1.1.1 まで公開した shop を静的 HTTP サーバーで http://localhost:8000/ に配信して、新しいディレクトリで始めます。

Git の `user.name` を設定していない場合は、環境変数 `FDL_AUTHOR_NAME` に公開する名前を設定してください。

## 依存関係を宣言してロックする

店舗ごとの売上を集計するデータセットを作り、`shop` を SemVer 範囲付きで依存関係に追加します。

```sh
mkdir totals && cd totals
fdl init
fdl install http://localhost:8000/ --name shop --version "^1.0.0"
```

URL から追加するときは `--name` が必要です。`fdl install owner/shop` のように名前で追加するときは、既定で `shop` を使います。表データは問い合わせの際に読み込みます。

この例では `datapackage.json` に次の宣言が入ります。

```json
{
  "dependencies": {
    "shop": {
      "url": "http://localhost:8000/",
      "version": "^1.0.0"
    }
  }
}
```

同時に、元の宣言、解決した URL、データセット ID、版、コミット ID、目録の SHA-256 ハッシュを `fdl-lock.json` に記録します。

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/lock.json",
  "lockfileVersion": 2,
  "dependencies": {
    "shop": {
      "url": "http://localhost:8000/",
      "id": "…",
      "version": "1.1.1",
      "commit": "01a2ab74-…",
      "requested": {"url": "http://localhost:8000/", "version": "^1.0.0"},
      "hash": "sha256:…"
    }
  }
}
```

CI でもチームメンバーの手元でも同じ上流スナップショットからビルドできるよう、`fdl-lock.json` は `datapackage.json` と一緒に Git で管理します。

依存名は `[a-z_][a-z0-9_]*` に一致する必要があり、環境変数の衝突を防ぐため `_version`・`_manifest`・`_token` で終わる名前は使えません。

## SQL で集計表を作る

`shop` は `fdl install` で付けた名前です。入力は `依存名.スキーマ名.表名` で指定します。次の SQL を `build.sql` に保存してください。

```sql
CREATE OR REPLACE TABLE totals AS
SELECT store, sum(amount) AS total
FROM shop.main.sales
GROUP BY store;
```

```sh
fdl sql build.sql
echo "SELECT * FROM totals ORDER BY store" | fdl sql -
fdl check
```

まとめて確定したい変更は同じファイルに書いてください。たとえば `DELETE` で `totals` を空にした後、続く `INSERT` に失敗しても、元の行が残ります。`fdl sql` を分けて実行すると、それぞれの変更が個別に確定します。FDL がトランザクションを管理するため、`BEGIN` や `COMMIT` は書かないでください。

`fdl sql` は作業用 DuckLake を既定のカタログ `lake` にします。表 `lake.main.totals` は次の実行でも読み取れます。公開するには別途 `fdl publish` を実行してください。対話的に調べるには、FDL が使う Python 版 DuckDB と同じバージョンの CLI を PATH に置き、`fdl duckdb` を実行します。

自動接続では毎回、宣言とロックを照合し、依存先の公開版と目録のハッシュを検証します。表のないパッケージも検証し、接続は省きます。表には認証不要の HTTP(S) 配信が必要です。表を持つ依存先には `lake`、`memory`、`system`、`temp` 以外の名前を付けてください。初回は DuckDB 拡張のダウンロードが必要になることがあります。信頼できる SQL だけを実行してください。

## Python と dbt から使う

`fdl-cli` をインストールした Python 環境で、`fdl.connect(root=".")` が返す DuckDB 接続を使います。

```python
import fdl

with fdl.connect() as db:
    print(db.sql("SELECT * FROM shop.main.sales LIMIT 5").fetchall())
```

既存の DuckDB 接続には `fdl.attach_inputs(db, root=".")` で入力だけを追加できます。既定のカタログは変わりません。既存のカタログと名前が重ならないようにしてください。

dbt-duckdb では同じ Python 環境に `fdl-cli` を入れ、プロジェクト直下に `fdl_inputs.py` を作ります。

```python
from dbt.adapters.duckdb.plugins import BasePlugin
import fdl


class Plugin(BasePlugin):
    def configure_connection(self, conn):
        fdl.attach_inputs(conn)
```

`profiles.yml` の出力設定に次の項目を入れます。書き込み先は dbt が開きます。依存先はプラグインが接続ごとに追加します。

```yaml
type: duckdb
path: ":memory:"
database: work
schema: main
extensions: [httpfs, iceberg, ducklake]
attach:
  - path: "ducklake:{{ env_var('FDL_WORKING') }}"
    alias: work
    is_ducklake: true
    options:
      data_path: "{{ env_var('FDL_DATA_PATH') }}"
      data_inlining_row_limit: 0
module_paths: ["."]
plugins:
  - module: fdl_inputs
```

`SELECT` 部分を dbt のテーブルモデルにして `fdl run -- dbt build` で実行します。`fdl run` 自体はローカルでロックを照合し、[環境変数](/ja/reference/cli) を渡します。独自のスクリプトで接続する場合は `fdl run -- python build.py` も使えます。`shop` の固定版の接続先は `FDL_DEP_SHOP`、目録は `FDL_DEP_SHOP_MANIFEST` です。

## ロック済みバージョンを更新・検証する

- `fdl list` は、宣言した依存関係ごとのバージョン範囲とロック済みバージョンを一覧にします
- `fdl install` は、未ロックまたは変更された宣言だけを解決します（既にロック済みのバージョンは勝手に上げません）
- `fdl install --frozen` — 検証には既存の `fdl-lock.json` が必要です。通信前にすべての依存宣言とロックを照合し、各公開先で固定した版と目録のハッシュを検証します。検証ではファイルを作成・更新しません。
- `fdl update`（または `fdl update shop`）は、宣言した SemVer 範囲に一致する最新の公開バージョンへロックを更新します
- `fdl uninstall shop` は、`datapackage.json` と `fdl-lock.json` の両方から依存関係を削除します

依存の固定版だけを更新した場合も、`fdl commit` で記録できます。

## 認証が必要な依存先

非公開の上流公開先には、依存ごとの環境変数または `~/.config/fdl/credentials.toml` で認証情報を渡します（[プライベート公開と認証](/ja/guides/authentication)・[認証情報の仕様](/ja/spec/credentials)）。

- CI やシェルでは `FDL_DEP_<NAME>_TOKEN`（例: `FDL_DEP_SHOP_TOKEN`）を設定します。`FDL_TOKEN` は `--from` で指定した公開先だけに送られ、依存先には転送されません
- または `~/.config/fdl/credentials.toml`（パーミッション `0600`）に、URL 単位の `token`・カスタム `headers`・`credential_process` を設定します
- トークンや秘密情報は `datapackage.json` や `fdl-lock.json` に書かないでください
