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
      "hash": "sha256:..."
    },
    "acme": {
      "url": "https://data.example.org/acme/",
      "requested": {"url": "https://data.example.org/acme/", "version": "^1.0.0"},
      "id": "0198a000-0000-7000-8000-000000000001",
      "version": "1.0.0",
      "commit": "019a0000-0000-7000-8000-000000000001",
      "hash": "sha256:..."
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

## コマンド

依存の解決・更新と、ビルドでの利用は別々のコマンドに分けます。

| コマンド | 動作 |
| --- | --- |
| `fdl install <url> --name <name> [--version <req>]` | `datapackage.json` に宣言を追加・更新し、`fdl-lock.json` へ解決結果を記録します |
| `fdl uninstall <name>` | `datapackage.json` と `fdl-lock.json` から宣言を削除します |
| `fdl list` | 宣言されている依存とロック済みバージョンを一覧表示します |
| `fdl install` | 未固定または宣言が変わった依存先だけを解決し、残りの固定版を維持します。 |
| `fdl install --frozen` | 既存のロックと全宣言を照合した後、配信先で固定版と目録ハッシュを検証します。ファイルは変更しません。 |
| `fdl update [name...]` | 指定した依存（省略時はすべて）を SemVer 範囲内の最新バージョンへ解決し直して `fdl-lock.json` を更新します |
| `fdl run -- COMMAND [ARGS...]` | DuckLake の作業先と固定した依存先を環境変数で渡し、コマンドを実行します |
| `fdl list --json` | 通信せずに宣言と照合し、固定内容を出力します。 |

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
      "hash": "sha256:..."
    }
  ]
}
```

ビルドでは保存したロックを使います。更新するときだけ `fdl update` を実行します。

## 静的レジストリからの名前解決

`fdl install OWNER/DATASET[@REQ] [--name ALIAS]` は、名前をデータセットのルート URL に変換し、URL 指定と同じ方法で依存を固定します。レジストリは複数のデータセットを置く基点です。専用の一覧ファイルや通知 API は不要です。

```sh
export FDL_REGISTRY=https://data.example.org/packages/
fdl log --from city/calendar
fdl url --from city/calendar 1.0.0
fdl install city/calendar@1.0.0
fdl install city/calendar@^1.0.0 --name holidays --registry https://other.example.org/
```

- 明示した `--registry`、環境変数 `FDL_REGISTRY` の順に基点を選びます。どちらも未指定なら Queria（`https://data.queria.io/datasets/`）に名前を送ります。非公開の名前を使う場合は事前に専用の基点を設定してください。失敗しても別のレジストリには問い合わせません。基点は HTTP(S) またはローカルの file URL です。認証情報、クエリ、フラグメントは含めません。
- 例の最初の名前は `https://data.example.org/packages/city/calendar/` に解決します。各部分の先頭は英数字か下線、以降は英数字、下線、ハイフン、ピリオドです。ASCII のみで大文字と小文字を区別します。公開者はこの URL に通常のデータセットを置きます。
- 別名を省略すると DATASET を依存名にします。依存名に使えない文字を含む場合は別名を明記します。既存の別名を別の URL や ID に付け替える場合は、先に削除します。
- 依存の `@1.0.0` は完全一致、`@^1.0.0` は互換範囲です。再インストール時に版を省略すると既存の宣言と固定版を維持します。初回の省略時や `@latest` の明示時は最新の有効な安定版を基準にキャレット範囲を保存します。接尾辞と `--version` は併用できません。`--version 1.0.0` も完全一致です。
- `log`、`url`、`diff`、`export` の `--from` と `mirror` の URL にも名前を指定できます。これらのバージョンは各コマンドの既存の引数で指定します。
- どの登録先でも URL と範囲のオブジェクトを保存します。短縮名は CLI の引数だけで使えます。ロックには解決済み URL を保存します。環境変数を変えても更新先は変わりません。URL 直指定は環境変数を無視します。URL と `--registry` の併用はエラーです。失敗時に別のレジストリを試しません。認証の範囲は解決後の URL を直接指定した場合と同じです。信頼する基点だけを指定してください。
