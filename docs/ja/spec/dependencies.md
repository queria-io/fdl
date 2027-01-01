---
title: 依存関係とロックファイル
description: datapackage.json での SemVer 依存宣言、Git 管理する fdl-lock.json、再現可能なビルドコマンドの仕様。
---

FDL はデータセットをバージョン付きパッケージとして扱います。データセットは `datapackage.json` に上流データセットの SemVer バージョン範囲を宣言し、解決したコミットとハッシュを `fdl-lock.json` に固定したうえで、ビルド時にデータ実体をローカルへコピーせずリモート参照します。

## 依存関係の宣言

ソースの `datapackage.json` で、データ依存を `fdl:dependencies`、外部の識別子定義の参照を `fdl:definitions` に宣言します。

```json
{
  "fdl:dependencies": {
    "places": {
      "url": "https://data.example.org/places/",
      "version": "^2.0.0"
    }
  },
  "fdl:definitions": {
    "acme": {
      "url": "https://data.example.org/acme/",
      "version": "^1.0.0"
    }
  }
}
```

- キーは `[a-z_][a-z0-9_]*` に一致するローカル識別子です。ただし、生成する環境変数（`FDL_DEP_<NAME>_VERSION`、`FDL_DEP_<NAME>_MANIFEST`、`FDL_DEP_<NAME>_TOKEN`）で `x` と `x_version` のような衝突が起きないよう、`_version`・`_manifest`・`_token` で終わる名前は使えません。これらの接尾辞は `dataset.json` と `lock.json` の両方で拒否します。
- `url` は上流データセットの読み取り用 URL（`https://`・`http://`・`file://`）で、認証情報・クエリ・フラグメントを含めてはいけません。
- `version` は SemVer のバージョン範囲指定（`^2.0.0`、`~2.1.0`、`=2.0.3`、`>=1.0.0 <2.0.0`、`*` など）です。
- `fdl publish` は破壊的なスキーマ変更でメジャーバージョンを上げるため、`^2.0.0` と書けば互換性のあるマイナー・パッチ更新だけを追従し、意図しない破壊的変更を防げます。

## ロックファイル（`fdl-lock.json`）

`fdl-lock.json` はデータセットリポジトリのルートに置き、再現可能なビルドのために Git で管理します。`https://fdl.queria.io/schemas/v2/lock.json` に準拠します。

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/lock.json",
  "lockfileVersion": 1,
  "dependencies": {
    "places": {
      "url": "https://data.example.org/places/",
      "requested": "^2.0.0",
      "id": "0199a000-0000-7000-8000-000000000001",
      "version": "2.1.3",
      "commit": "019b57a1-0000-7000-8000-000000000001",
      "path": "datapackage-019b57a1-0000-7000-8000-000000000001.json",
      "hash": "sha256:...",
      "catalog": "https://data.example.org/places/rest/019b57a1-0000-7000-8000-000000000001"
    }
  },
  "definitions": {
    "acme": {
      "url": "https://data.example.org/acme/",
      "requested": "^1.0.0",
      "id": "0198a000-0000-7000-8000-000000000001",
      "version": "1.0.0",
      "commit": "019a0000-0000-7000-8000-000000000001",
      "path": "datapackage-019a0000-0000-7000-8000-000000000001.json",
      "hash": "sha256:...",
      "entities": ["acme.customer"]
    }
  }
}
```

- `catalog` は**任意項目**です。Iceberg メタデータを持たない Data Package のみのデータセットも、`path` 経由でロック・参照できます。
- `definitions.<name>.entities` は、そのバージョンが定義する識別子名（および `former_names`）をキャッシュします。これにより `fdl check` がオフラインで動作します。
- バージョン解決では `fdl:expired` または `fdl:withdrawn` が付いたバージョンを除き、`requested` を満たす最も大きいバージョンを選びます。

## コマンド

依存の解決・更新と、ビルドでの利用は別々のコマンドに分けます。

| コマンド | 動作 |
| --- | --- |
| `fdl dep add <name> <url> [--version <req>] [--definitions]` | `datapackage.json` に宣言を追加・更新し、`fdl-lock.json` へ解決結果を記録します |
| `fdl dep remove <name> [--definitions]` | `datapackage.json` と `fdl-lock.json` から宣言を削除します |
| `fdl dep list` | 宣言されている依存とロック済みバージョンを一覧表示します |
| `fdl lock` | 未固定または変更した宣言を解決し、宣言から消えた項目を除きます。条件が変わらない項目は固定したバージョンを維持します |
| `fdl lock --verify` | 既存のロックと宣言を照合し、固定したバージョンと目録のハッシュを公開先で確認します。ファイルは作成・更新しません |
| `fdl update [name...]` | 指定した依存（省略時はすべて）を SemVer 範囲内の最新バージョンへ解決し直して `fdl-lock.json` を更新します |
| `fdl env` | `fdl-lock.json` だけをオフラインで読み込み、ビルドツール向けの環境変数を出力します（`$GITHUB_ENV` などに渡せます） |
| `fdl run -- <command...>` | `fdl-lock.json` だけをオフラインで読み込み、依存の環境変数を注入して `<command...>` を実行します |

`fdl lock --verify` には既存の `fdl-lock.json` が必要です。依存と定義の両方について、名前の過不足、URL や要求範囲（`requested`）の違い、範囲外のバージョンがあれば、公開先に接続する前に失敗します。範囲の表記だけの変更も検出します。公開先では、固定したバージョンが有効で、コミット、目録パス、SHA-256、データセット ID が一致することを確認します。記録したカタログがあれば接続設定も取得します。失敗時は終了コードが 0 以外になり、新しいバージョンは選びません。

以前の `--verify` で不足分を解決していた場合は、手元で `fdl lock` を実行し、差分を確認してからロックファイルをコミットしてください。依存も定義もなくロックファイルを管理しないプロジェクトでは、この検査を省略できます。

## ビルド用の環境変数

各依存 `<name>`（大文字化した `<NAME>`）について、`fdl env` と `fdl run` は次の 3 種類の環境変数を提供します。

| 環境変数 | 値 |
| --- | --- |
| `FDL_DEP_<NAME>` | 固定した Iceberg REST カタログのエンドポイント（`https://…/rest/<commit>`）。`catalog` がない場合は出力しません |
| `FDL_DEP_<NAME>_MANIFEST` | 固定したコミット目録の完全 URL（`https://…/datapackage-<commit>.json`） |
| `FDL_DEP_<NAME>_VERSION` | ロックされた厳密な SemVer バージョン（例：`2.1.3`） |

ビルドはこれらの固定エンドポイントを使って HTTP 経由で直接データを読み込みます。FDL はデータ実体のローカルキャッシュを持ちません。

## コミット時の整合性検査と CI 運用

- `fdl commit` は `datapackage.json` の全宣言と `fdl-lock.json` が一致すること（URL の一致、ロック済みバージョンが `version` 範囲を満たすこと、未ロックや余分な項目がないこと）を検証し、解決済みバージョンを目録の `fdl:dependencies`・`fdl:definitions` に記録します。目録内でも `fdl-lock.json` と同じ `version` と `commit` を使います（`fdl:version` や `fdl:commit` は使いません）。

```json
{
  "fdl:dependencies": [
    {
      "name": "places",
      "url": "https://data.example.org/places/",
      "id": "0199a000-0000-7000-8000-000000000001",
      "version": "2.1.3",
      "commit": "019b57a1-0000-7000-8000-000000000001",
      "hash": "sha256:..."
    }
  ]
}
```

- **再現ビルドを行う CI** では、Git にコミット済みの `fdl-lock.json` に対してそのまま `fdl run -- <ビルド>` を実行します。
- **定期実行で上流更新に自動追従する CI** では、`fdl update && fdl run -- <ビルド> && fdl commit` を実行することで、宣言した SemVer 範囲内の互換更新だけを自動的に取り込めます。
