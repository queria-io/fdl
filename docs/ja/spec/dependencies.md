---
title: 依存関係とロックファイル
description: datapackage.json での SemVer 依存宣言、Git 管理する fdl-lock.json、再現可能なビルドコマンドの仕様。
---

FDL はデータセットをバージョン付きパッケージとして扱います。データセットは `datapackage.json` に上流データセットの SemVer バージョン範囲を宣言し、解決したコミットとハッシュを `fdl-lock.json` に固定したうえで、ビルド時にデータ実体をローカルへコピーせずリモート参照します。

## 依存関係の宣言

語彙パッケージの特定の版が必要なときは、ほかのデータと同じく `dependencies` に宣言して固定します。列に `rdfType` を書くだけなら依存宣言は不要です。

宣言とロックは別名をキーにします。公開目録ではルートの `dependencies` 配列に固定した入力を記録します。


```json
{
  "dependencies": {
    "places": {"url": "https://data.queria.io/datasets/city/places/", "version": "^2.0.0"},
    "acme": {
      "url": "https://data.example.org/acme/",
      "version": "^1.0.0"
    }
  }
}
```

- 別名は `[a-z_][a-z0-9_]*` です。省略すると `abc-def`、`123`、`new_token` はそれぞれ `abc_def`、`_123`、`new_token_data` になります。SDK が予約する接尾辞は `_version`、`_manifest`、`_token` です。重複する場合は別名を指定します。
- `url` は上流データセットの読み取り用 URL（`https://`・`http://`・`file://`）で、認証情報・クエリ・フラグメントを含めてはいけません。
- `version` は完全一致（`1.2.3`）、`^1.2.3`、`~1.2.3`、`*`、または `>=1.0.0, <2.0.0` のようなカンマ区切りの比較式です。比較演算子は `=`、`>`、`>=`、`<`、`<=` です。各版は先頭ゼロのない3つの非負整数（各 9007199254740991 以下）で表し、プレリリースとビルド情報は使えません。`1.*` や `^1` などの省略形、`latest` は保存できません。
- `fdl publish` は破壊的なスキーマ変更でメジャーバージョンを上げるため、`^2.0.0` と書けば互換性のあるマイナー・パッチ更新だけを追従し、意図しない破壊的変更を防げます。

## ロックファイル（`fdl-lock.json`）

`fdl-lock.json` はデータセットリポジトリのルートに置き、再現可能なビルドのために Git で管理します。`https://fdl.queria.io/schemas/v2/lock.json` に準拠します。

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/lock.json",
  "lockfileVersion": 2,
  "dependencies": {
    "places": {
      "url": "https://data.queria.io/datasets/city/places/",
      "requested": {"url": "https://data.queria.io/datasets/city/places/", "version": "^2.0.0"},
      "id": "0199a000-0000-7000-8000-000000000001",
      "version": "2.1.3",
      "commit": "019b57a1-0000-7000-8000-000000000001",
      "hash": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    },
    "acme": {
      "url": "https://data.example.org/acme/",
      "requested": {"url": "https://data.example.org/acme/", "version": "^1.0.0"},
      "id": "0198a000-0000-7000-8000-000000000001",
      "version": "1.0.0",
      "commit": "019a0000-0000-7000-8000-000000000001",
      "hash": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    }
  }
}
```

- ロック形式 2 の各データ依存は `requested`、`url`、`id`、`version`、`commit`、`hash` の6項目です。`requested` には元の宣言をそのまま保存します。別名をキーとし、同じ名前の別の版を別名で追加できます。
- `fdl check` は固定内容を手元で検査します。`fdl install --frozen` は配信先の目録も照合します。
- 0.55.0 の形式 1 のロックと対になった `fdl:dependencies` は、メモリ上で読み替えます。`definitions` を含むロックには対応しません。引数なしの `fdl install` と `fdl install --frozen` は固定版もファイルも変更しません。後者は旧 `path` と公開先の一覧行も照合します。旧 `catalog` があれば固定 REST の URL と一致する必要があります。
- `fdl update NAME` は指定した依存を宣言の範囲で解決し直し、形式 2 で保存します。ほかの依存の固定版は維持します。
- バージョン解決では `fdl:expired` または `fdl:withdrawn` が付いたバージョンを除き、`requested` を満たす最も大きいバージョンを選びます。
- 同じデータセット ID と版に対して、現在のロックにあるコミットやハッシュが変わる場合は、別名で追加するときも拒否します。古い版に戻すには `fdl install city/places@2.0.0 --name places` のように版を指定します。
- `fdl update places` で他の依存は変更しません。他の宣言とロックが一致しない場合は、先に `fdl install` で解消します。
- HTTP(S) 配信では `file:` 依存を含むコミットを push・publish できません。依存先を HTTP(S) に移して新しくコミットしてください。ローカル限定の配布には host add の `--url` で file URL を指定します。

操作手順は[依存先の追加と更新](/ja/using/install)、名前の解決は[レジストリ仕様](/ja/spec/registry)を参照してください。

## コミット時の整合性検査と CI 運用

- `fdl commit` は `datapackage.json` の全宣言と `fdl-lock.json` が一致すること（URL の一致、ロック済みバージョンが `version` 範囲を満たすこと、未ロックや余分な項目がないこと）を検証し、解決済みバージョンを目録の `dependencies` に記録します。目録内でも `fdl-lock.json` と同じ `version` と `commit` を使います（`fdl:version` や `fdl:commit` は使いません）。

```json
{
  "dependencies": [
    {
      "name": "places",
      "url": "https://data.queria.io/datasets/city/places/",
      "id": "0199a000-0000-7000-8000-000000000001",
      "version": "2.1.3",
      "commit": "019b57a1-0000-7000-8000-000000000001",
      "hash": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    }
  ]
}
```

ビルドでは保存したロックを使います。更新するときだけ `fdl update` を実行します。
