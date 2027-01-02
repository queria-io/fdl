---
title: データパッケージ
description: 表、名前付きファイル、依存先を宣言し、コミットで固定する仕様。
---

パッケージは、ひとつの恒久 ID の下に表、ファイル、固定した依存先をまとめます。版ごとにすべての内容が確定します。表を持たず、名前付きファイルと依存関係だけを含めることもできます。

## 3 種類のファイル

| ファイル | 役割 |
| --- | --- |
| 手元の `datapackage.json` | ID、説明、依存先のバージョン範囲、名前付きファイルを宣言 |
| 公開先の `datapackage.json` | 版ごとに固定した目録の場所を列挙 |
| 公開先の `datapackage-<commit>.json` | 固定したデータと、作成時に使った依存先の版を記録 |

## ソースの宣言

必須項目は `name` と `id` です。`id` には `fdl init` が発行した UUID を使い続けます。以下はファイル `guide` と依存先 `rates` を加えた例です。

```json
{
  "name": "report",
  "id": "019a3c4e-0000-7000-8000-000000000001",
  "resources": [{"name": "guide", "path": "notes/guide.md"}],
  "dependencies": {
    "rates": {"url": "https://data.example.org/rates/", "version": "^1.0.0"}
  }
}
```

ファイルのパスはプロジェクトのルートからの相対パスです。FDL は作業用カタログから表を取得します。依存先の確定版は[ロックファイル](/ja/spec/dependencies)、表の説明は任意の[メタデータファイル](/ja/spec/metadata)に置きます。公開した表は[公開先の配置](/ja/spec/layout)に従って読み取ります。

## コミットの目録

コミットの目録は公開先のルートに置きます。文書や資産の相対パスはこのルートを基準に解決します。

コミットの目録は `https://fdl.queria.io/schemas/v2/manifest.json` に従います。Data Package の記述項目を利用しますが、テーブルに `path` や `data` がないため Data Package 2.0 への完全準拠はうたいません。標準プロパティ（`id`・`name`・`title`・`description`・`keywords`・`languages`・`homepage`・`created`・`licenses`・`sources`・`contributors`・`resources`）にデータセットの基本メタデータを置き、FDL 独自の拡張には `fdl:` + lowerCamelCase を使います（詳しくは[メタデータと出力](/ja/spec/metadata)を参照してください）。

### テーブルの resource

- すべてのテーブルの resource は、`type: "table"`、`format: "parquet"`、`mediatype: "application/vnd.apache.parquet"`、`schema` を持ちます。`type: "table"` の無い resource はテーブルではありません。
- `name` は `fdl add` で `main` に取り込んだテーブルも含め、**常に `<schema>.<table>`（例：`main.sales`）の完全修飾名**にします。
- 新しいコミットのテーブルには `path` と `fdl:files` を書きません。ファイル、列、削除した行、統計は Iceberg から取得します。バージョン一覧や文書の `path` は引き続き使えます。
列 ID、採番済みの最大 ID、精密な型、入れ子の構造は Iceberg に記録します。固定版の REST カタログから物理スキーマを取得します。目録には列名、一般的な型、説明、キーを残します。表のないパッケージでは Iceberg を参照する必要はありません。

書き手には `commits/<commit>/recovery.json` が必要です。`commit` と、必要に応じて `catalog`（保存した DuckLake データベース）、`parent`、`base`、`files`（元の相対パス）、`deletes`（DuckLake の削除元）を記録します。目録のハッシュはこの記録を含みません。復元には信頼できる保存先を使います。読み手には不要です。

### コミットの目録に記録するキー

テーブルの制約は Table Schema 2.0 に合わせて `schema` の下に記録します。

- `schema.primaryKey`: 列名の配列（NULL と重複を許しません）
- `schema.uniqueKeys`: 列名配列の配列（構成する列のいずれかが NULL の行は検査から除きます）
- `schema.foreignKeys`: `{ "fields": [...], "reference": { "resource"?: "<schema>.<table>", "fields": [...] } }` の配列（自己参照は `resource` を省略します。参照先の列は主キーまたは一意キーである必要があり、全列に値がある行には参照先の行が必要です）

`fdl:unchecked` には、コミット時に検証できなかった制約の種類（`primary_key`・`unique_keys`・`foreign_keys`）を記録します。空配列の場合は、宣言されたすべてのキーが検査を通過したことを意味します。

### 名前付きファイルのリソース

[名前付きファイル](/ja/creating/resources)は `name` で探し、パッケージのルートから `path` を解決します。内容が同じファイルは保存先を共有します。

```json
{
  "name": "financials",
  "path": "assets/<SHA-256>",
  "bytes": 2048,
  "hash": "sha256:<SHA-256>",
  "format": "yaml",
  "mediatype": "application/yaml"
}
```

### ガイドとファイル一覧

`fdl add --files` が作る Iceberg 表 `fdl.resources` は、論理名 `name` を主キーとし、公開先のルートからの相対パス `path`、メディア型 `mediatype`、バイト数 `bytes`、`sha256:` 付きの `hash` を持ちます。目録にはこの表を記載し、各行を重ねて列挙しません。

ガイドと表の行が参照するファイルも `assets/<SHA-256>` に保存します。ガイドの名前には元のパスを使います。

```json
{
  "name": "README.md",
  "path": "assets/<SHA-256 of the content>",
  "bytes": 7,
  "hash": "sha256:<SHA-256 of the content>",
  "mediatype": "text/markdown",
  "fdl:about": [""],
  "fdl:role": "guide"
}
```

- `fdl:about` は、その文書が説明するスキーマとテーブル（`<schema>.<table>`）の一覧です。データセット全体は `""` で表します。
- `fdl:role` は `guide` または `image` です。
- ガイドの翻訳は `fdl:about` や `fdl:role` を持たず、`fdl:translationOf` に元のガイド名、`fdl:language` に BCP 47 言語タグを持ちます。元のガイドの言語は `languages[0]` です。

### コミット全体のプロパティ

| プロパティ | 内容 |
| --- | --- |
| `id` | データセットの変わらない UUID |
| `fdl:commit` | このコミットの UUIDv7 |
| `created`・`fdl:author`・`fdl:message` | コミットの時刻・作者・メッセージ |
| `fdl:gitHead` | チェックアウトしていた Git のコミットハッシュ（ある場合） |
| `fdl:restored` | 内容を復元した元のコミット（ある場合） |
| `dependencies` | データの作成に使った上流データセットの固定バージョン |
