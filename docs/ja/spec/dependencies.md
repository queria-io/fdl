---
title: 依存関係とロックファイル
description: datapackage.json での SemVer 依存宣言、Git 管理する fdl-lock.json、再現可能なビルドコマンドの仕様。
---

FDL はデータセットをバージョン付きパッケージとして扱います。データセットは `datapackage.json` に上流データセットの SemVer バージョン範囲を宣言し、解決したコミットとハッシュを `fdl-lock.json` に固定したうえで、ビルド時にデータ実体をローカルへコピーせずリモート参照します。

## 依存関係の宣言

語彙パッケージの特定の版が必要なときは、ほかのデータと同じく `dependencies` に宣言して固定します。列に `rdfType` を書くだけなら依存宣言は不要です。

手元の宣言とロックでは別名をキーにします。公開コミットでは、ルートの `dependencies` に固定した依存先の配列を、各表の `dependencies` にその表の作成に使った別名の配列を記録します。

既存の宣言とバージョン2のロックは `fdl config migrate` で統合できます。別名が同じで宣言や固定版が異なる場合は停止します。別々の名前を付けてから再実行してください。非公開の依存先には依存先ごとの認証情報を設定してください。

```json
{
  "dependencies": {
    "places": "city/places@^2.0.0",
    "acme": {
      "url": "https://data.example.org/acme/",
      "version": "^1.0.0"
    }
  }
}
```

- キーは `[a-z_][a-z0-9_]*` に一致するローカル識別子です。ただし、生成する環境変数（`FDL_DEP_<NAME>_VERSION`、`FDL_DEP_<NAME>_MANIFEST`、`FDL_DEP_<NAME>_TOKEN`）で `x` と `x_version` のような衝突が起きないよう、`_version`・`_manifest`・`_token` で終わる名前は使えません。これらの接尾辞は `dataset.json` と `lock.json` の両方で拒否します。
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
      "requested": "city/places@^2.0.0",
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
- `fdl env`、`fdl run` は通信せずに宣言との一致を検査します。`fdl lock --verify` は公開先の版一覧から目録の位置を確認し、内容のハッシュと ID を照合します。ロックを変更しません。
- 旧形式のロックを置き換える場合は確定版を控え、同じ版を明示して再作成し、コミットとハッシュを照合してください。範囲指定から作り直すと、より新しい版を選ぶことがあります。
- バージョン解決では `fdl:expired` または `fdl:withdrawn` が付いたバージョンを除き、`requested` を満たす最も大きいバージョンを選びます。

## コマンド

依存の解決・更新と、ビルドでの利用は別々のコマンドに分けます。

| コマンド | 動作 |
| --- | --- |
| `fdl add <name> <url> [--version <req>]` | `datapackage.json` に宣言を追加・更新し、`fdl-lock.json` へ解決結果を記録します |
| `fdl remove <name>` | `datapackage.json` と `fdl-lock.json` から宣言を削除します |
| `fdl list` | 宣言されている依存とロック済みバージョンを一覧表示します |
| `fdl lock [--verify]` | 未解決または変更された宣言だけを解決して `fdl-lock.json` を更新し、既存のロックは保ちます。`--verify` はロック済みハッシュと有効性をオンラインで検査します  検証には既存の `fdl-lock.json` が必要です。通信前にすべての依存宣言とロックを照合し、各公開先で固定した版と目録のハッシュを検証します。検証ではファイルを作成・更新しません。 |
| `fdl update [name...]` | 指定した依存（省略時はすべて）を SemVer 範囲内の最新バージョンへ解決し直して `fdl-lock.json` を更新します |
| `fdl env` | `fdl-lock.json` だけをオフラインで読み込み、ビルドツール向けの環境変数を出力します（`$GITHUB_ENV` などに渡せます） |
| `fdl run -- <command...>` | `fdl-lock.json` だけをオフラインで読み込み、依存の環境変数を注入して `<command...>` を実行します |

## ビルド用の環境変数

各依存 `<name>`（大文字化した `<NAME>`）について、`fdl env` と `fdl run` は次の 3 種類の環境変数を提供します。

| 環境変数 | 値 |
| --- | --- |
| `FDL_DEP_<NAME>` | 固定した Iceberg REST カタログのエンドポイント（`https://…/rest/<commit>`）。実際の利用には公開先が REST に対応している必要があります |
| `FDL_DEP_<NAME>_MANIFEST` | 固定したコミット目録の完全 URL（`https://…/datapackage-<commit>.json`） |
| `FDL_DEP_<NAME>_VERSION` | ロックされた厳密な SemVer バージョン（例：`2.1.3`） |

オフラインで生成する目録 URL は新形式の配置を前提にします。旧形式の目録を読むときは、版一覧の `path` を使ってください。

ビルドはこれらの固定エンドポイントを使って HTTP 経由で直接データを読み込みます。FDL はデータ実体のローカルキャッシュを持ちません。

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

- **再現ビルドを行う CI** では、Git にコミット済みの `fdl-lock.json` に対してそのまま `fdl run -- <ビルド>` を実行します。
- **定期実行で上流更新に自動追従する CI** では、`fdl update && fdl run -- <ビルド> && fdl commit` を実行することで、宣言した SemVer 範囲内の互換更新だけを自動的に取り込めます。

## 静的レジストリからの名前解決

`fdl add [ALIAS] OWNER/DATASET[@REQ]` は、名前をデータセットのルート URL に変換し、URL 指定と同じ方法で依存を固定します。レジストリは複数のデータセットを置く基点です。専用の一覧ファイルや通知 API は不要です。

```sh
export FDL_REGISTRY=https://data.example.org/packages/
fdl log --from city/calendar
fdl url --from city/calendar 1.0.0 --sql
fdl add city/calendar@1.0.0
fdl add holidays city/calendar@^1.0.0 --registry https://other.example.org/
```

- 明示した `--registry`、環境変数 `FDL_REGISTRY` の順に基点を選びます。どちらも未指定なら Queria（`https://data.queria.io/datasets/`）に名前を送ります。非公開の名前を使う場合は事前に専用の基点を設定してください。失敗しても別のレジストリには問い合わせません。基点は HTTP(S) またはローカルの file URL です。認証情報、クエリ、フラグメントは含めません。
- 例の最初の名前は `https://data.example.org/packages/city/calendar/` に解決します。各部分の先頭は英数字か下線、以降は英数字、下線、ハイフン、ピリオドです。ASCII のみで大文字と小文字を区別します。公開者はこの URL に通常のデータセットを置きます。
- 別名を省略すると DATASET を依存名にします。依存名に使えない文字を含む場合は別名を明記します。既存の別名を別の URL や ID に付け替える場合は、先に削除します。
- 依存の `@1.0.0` は完全一致、`@^1.0.0` は互換範囲です。`@latest` と省略時は最新の有効な安定版を基準にキャレット範囲を保存します。接尾辞と `--version` は併用できません。`--version 1.0.0` も完全一致です。
- `log`、`url`、`diff`、`export` の `--from` と `mirror` の URL にも名前を指定できます。これらのバージョンは各コマンドの既存の引数で指定します。
- 既定の登録先は名前と範囲、他の登録先は URL と範囲のオブジェクトを宣言します。ロックには解決済み URL を保存します。環境変数を変えても更新先は変わりません。URL 直指定は環境変数を無視します。URL と `--registry` の併用はエラーです。失敗時に別のレジストリを試しません。認証の範囲は解決後の URL を直接指定した場合と同じです。信頼する基点だけを指定してください。
