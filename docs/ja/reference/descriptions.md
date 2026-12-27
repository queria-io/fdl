---
title: 説明ファイルの JSON Schema
description: データセット、スキーマ、テーブルに合った JSON Schema を選び、説明ファイルをまとめて検証します。
---

FDL は同梱の 3 つの JSON Schema（Draft 2020-12）で説明を検証します。次の表から各定義を開けます。使えるプロパティは `properties`、必須のプロパティは `required` にあります。

| 説明 | ファイル | 必須のプロパティ |
| --- | --- | --- |
| [データセット](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/dataset/v1.json) | ソースの `datapackage.json` | `name` |
| [スキーマ](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/schema/v1.json) | `*.fdl.yml` または `*.fdl.md` のフロントマター | `schema` |
| [テーブル](https://github.com/queria-io/fdl/blob/v2/crates/fdl/schemas/table/v1.json) | `*.fdl.yml` または `*.fdl.md` のフロントマター | `table` |

任意のプロパティ `$schema` は定義を識別します。省いても FDL は手元でファイルを検証します。エディターでローカルの定義を使う場合は、3 つのディレクトリを同じ階層に置きます。スキーマとテーブルの定義は、多言語のテキストなどの共通の型を `../dataset/v1.json` から参照します。

## ファイルをまとめて検証する

[FDL をインストール](/ja/getting-started#インストール)して、空のディレクトリで始めます。

```sh
fdl init --name shop
printf 'store,amount\nUeno,800\n' > sales.csv
fdl add sales.csv
```

ソースの `datapackage.json` には、次のプロパティが含まれます。コミットに必要な永続的な ID の `fdl:id` と、データを記述する `resources` も残します。

```json
{
  "$schema": "https://fdl.queria.io/schemas/dataset/v1.json",
  "name": "shop"
}
```

スキーマの説明を `main.fdl.yml` に保存します。

```yaml
$schema: https://fdl.queria.io/schemas/schema/v1.json
schema: main
title: Store records
```

テーブルの説明を `sales.fdl.yml` に保存します。`columns` の各項目にテーブルの列名を書きます。

```yaml
$schema: https://fdl.queria.io/schemas/table/v1.json
table: main.sales
title: Sales
columns:
  - name: amount
    description: Total price including tax
```

```sh
fdl check
fdl preview
```

`fdl check` はプロパティの名前と型を検証し、説明をスキーマ、テーブル、列と照合します。未知のプロパティがある場合は、エラーに示されたファイルとプロパティのパスを確認します。未知の列がある場合は、列名を `datapackage.json` のフィールド名と照合します。プレビューでは `main.sales` の列は 2 つ、説明がある列は 1 つです。
