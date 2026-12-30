---
title: 説明ファイルの JSON Schema
description: データセット、スキーマ、テーブル、目録、カタログ、ロックファイルの v2 JSON Schema を参照し、ファイルをまとめて検証します。
---

FDL は同梱の `/schemas/v2/` 配下の JSON Schema（Draft 2020-12）で、ソースの説明ファイル、公開する目録、バージョン一覧、ロックファイルを検証します。

| 文書 | スキーマ URL | ファイル | 必須のプロパティ |
| --- | --- | --- | --- |
| [データセット](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/v2/dataset.json) | `https://fdl.queria.io/schemas/v2/dataset.json` | ソースの `datapackage.json` | `name` |
| [スキーマ](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/v2/schema.json) | `https://fdl.queria.io/schemas/v2/schema.json` | `*.fdl.yml` または `*.fdl.md` のフロントマター | `schema` |
| [テーブル](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/v2/table.json) | `https://fdl.queria.io/schemas/v2/table.json` | `*.fdl.yml` または `*.fdl.md` のフロントマター | `table`（`<schema>.<table>`） |
| [コミット目録](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/v2/manifest.json) | `https://fdl.queria.io/schemas/v2/manifest.json` | 公開先の `datapackage-<commit>.json` | `name`, `resources` |
| [バージョン一覧](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/v2/catalog.json) | `https://fdl.queria.io/schemas/v2/catalog.json` | 公開先の `datapackage.json` | `profile`, `resources` |
| [ロックファイル](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/v2/lock.json) | `https://fdl.queria.io/schemas/v2/lock.json` | `fdl-lock.json` | `lockfileVersion` |

任意のプロパティ `$schema` はエディター向けの定義を識別します。省いても FDL は手元の同梱スキーマでファイルを検証します。ソースの各項目がコミット時・エクスポート時に Data Package 2.0 へどう正規化されるかは[メタデータとエクスポートの仕様](/ja/spec/metadata)を見てください。

ソースファイルでは、永続的なデータセット ID に `id`（UUID）、タグに `keywords` を使います。移行期間のため以前の `fdl:id` と `topics` も受理しますが、同じ場所に新旧両方の名前を同時に書くとエラーになります。

## ファイルをまとめて検証する

[FDL をインストール](/ja/getting-started#インストール)して、空のディレクトリで始めます。

```sh
fdl init --name shop
printf 'store,amount\nUeno,800\n' > sales.csv
fdl table add sales.csv
```

ソースの `datapackage.json` には次のプロパティが含まれます。コミットに必要な永続的な `id` と、データを記述する `resources` も残します。

```json
{
  "$schema": "https://fdl.queria.io/schemas/v2/dataset.json",
  "id": "019a3c4e-0000-7000-8000-000000000001",
  "name": "shop",
  "keywords": ["retail"]
}
```

スキーマの説明を `main.fdl.yml` に保存します。

```yaml
$schema: https://fdl.queria.io/schemas/v2/schema.json
schema: main
title: Store records
```

テーブルの説明を `sales.fdl.yml` に保存します。`table` には修飾名 `<schema>.<table>`（`main.sales` など）を書きます。`columns` の各項目にテーブルの列名を書きます。

```yaml
$schema: https://fdl.queria.io/schemas/v2/table.json
table: main.sales
title: Sales
columns:
  - name: amount
    description: Total price including tax
```

```sh
fdl check
```

`fdl check` はプロパティの名前と型を検証し、説明をスキーマ、テーブル、列と照合したうえでテーブルの概要を表示します。未知のプロパティがある場合は、エラーに示されたファイルとプロパティのパスを確認します。未知の列がある場合は、列名を `datapackage.json` のフィールド名と照合します。出力では `main.sales` の列は 2 つ、説明がある列は 1 つです。
