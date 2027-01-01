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
fdl add shop http://localhost:8000/ --version "^1.0.0"
```

`fdl add` は `datapackage.json` を更新します。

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

## ロックした入力でビルドを実行する

`fdl run` は通信せずに宣言とロックを照合します。公開先も確認するには、事前に `fdl lock --verify` を実行してください。

```sh
fdl run -- python build.py
fdl run -- dbt build
```

Python の `build.py` で依存先 `shop` と書き込み先を取得する例です。

```python
import os
from pathlib import Path

catalog = Path(os.environ["FDL_WORKING"])
data_path = os.environ["FDL_DATA_PATH"]
shop = os.environ["FDL_DEP_SHOP"]
manifest = os.environ["FDL_DEP_SHOP_MANIFEST"]
```

dbt のプロファイルやモデルでは `env_var('FDL_WORKING')`、`env_var('FDL_DATA_PATH')`、`env_var('FDL_DEP_SHOP')` を参照します。接続やテーブルの作成は各ツールが行います。[環境変数一覧](/ja/reference/cli)

## ロック済みバージョンを更新・検証する

- `fdl list` は、宣言した依存関係ごとのバージョン範囲とロック済みバージョンを一覧にします
- `fdl lock` は、未ロックまたは変更された宣言だけを解決します（既にロック済みのバージョンは勝手に上げません）
- `fdl lock --verify` — 検証には既存の `fdl-lock.json` が必要です。通信前にすべての依存宣言とロックを照合し、各公開先で固定した版と目録のハッシュを検証します。検証ではファイルを作成・更新しません。
- `fdl update`（または `fdl update shop`）は、宣言した SemVer 範囲に一致する最新の公開バージョンへロックを更新します
- `fdl remove shop` は、`datapackage.json` と `fdl-lock.json` の両方から依存関係を削除します

ロックファイルの更新だけでは `nothing to commit` になります。新しい上流バージョンは、次にデータや説明を変更したコミットで記録されます。

## 認証が必要な依存先

非公開の上流公開先には、依存ごとの環境変数または `~/.config/fdl/credentials.toml` で認証情報を渡します（[プライベート公開と認証](/ja/guides/authentication)・[認証情報の仕様](/ja/spec/credentials)）。

- CI やシェルでは `FDL_DEP_<NAME>_TOKEN`（例: `FDL_DEP_SHOP_TOKEN`）を設定します。`FDL_TOKEN` は `--from` で指定した公開先だけに送られ、依存先には転送されません
- または `~/.config/fdl/credentials.toml`（パーミッション `0600`）に、URL 単位の `token`・カスタム `headers`・`credential_process` を設定します
- トークンや秘密情報は `datapackage.json` や `fdl-lock.json` に書かないでください
