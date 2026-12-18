---
title: テーブルと列に説明を付ける
---

[CSV からテーブルを作る](/ja/guides/csv) の例では、二つの町が同じ郵便番号を使います。郵便番号だけで配達記録を結合すると件数を二重に数えるおそれがあるので、列の説明に明記します。

## 既存のテーブルから説明の雛形を作る

`fdl run` の実行後、または保存済みのコミットから、テーブルごとに説明用のファイルを作れます。

```sh
fdl docs init main.places
```

FDL は列名と型を確認し、既存のコメントや dbt の説明を利用して `main/places.fdl.yml` を作ります。定義済みの項目は重複させません。テーブル名を省略すると全テーブルが対象です。既存の `.fdl.yml` や `.fdl.md` はそのまま残します。

説明を編集したら、整合性を確認して新しいコミットに保存します。

```sh
fdl docs validate
fdl commit
fdl preview
```

## datapackage.json を編集する

プロジェクト直下の `datapackage.json` を開きます。SQL で使う名前は変えずに、表示名を `title` に書きます。この例では英語を使いますが、日本語でも書けます。

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "places",
  "title": "Town directory",
  "description": "Example towns grouped by postal code.",
  "resources": [
    {
      "name": "main.places",
      "title": "Towns",
      "description": "One row per town.",
      "type": "table",
      "format": "csv",
      "path": "data/places.csv",
      "schema": {
        "fields": [
          {
            "name": "postal_code",
            "type": "string",
            "title": "Postal code",
            "description": "Keep leading zeros. Multiple towns can share a code."
          },
          {"name": "town", "type": "string", "title": "Town name"}
        ]
      }
    }
  ]
}
```

`fdl build` を実行し、`dist/datapackage.json` を開きます。`main.places` の参照先は Iceberg メタデータに変わりますが、テーブル名と `postal_code` の説明は残ります。カタログではテーブル本体をダウンロードせずに説明を読めます。

## テーブルごとに YAML を書く

データセットの名前と概要、各テーブルの入力ファイル、列名、型は `datapackage.json` に残します。上の例からテーブルと列の表示名・説明を取り出し、`main/places.fdl.yml` に移します。

```yaml
name: places
title: Towns
description: One row per town.
columns:
  - name: postal_code
    title: Postal code
    description: Keep leading zeros. Multiple towns can share a code.
  - name: town
    title: Town name
```

`fdl commit` 時に FDL は `main/places` をテーブル名 `main.places` に対応付け、列名を使って説明を追加します。入力ファイルは変わりません。配布用の目録には JSON に直接書いた場合と同じ説明が入ります。

## ガイドも一緒に書く

テーブルの定義と長い説明を一緒に書くには、YAML ファイルの代わりに `main/places.fdl.md` を使います。冒頭の二つの `---` の間に同じ YAML を書きます。

```markdown
---
name: places
title: Towns
description: One row per town.
columns:
  - name: postal_code
    title: Postal code
    description: Keep leading zeros. Multiple towns can share a code.
  - name: town
    title: Town name
---

# Looking up a town

A lookup for `0012345` returns both East and West.
Check the town name before joining delivery records.
```

本文は配布物の `docs/main/places.md` に入ります。テーブルの一覧には短い `description` を使います。利用者は配布用の目録とガイドから説明を読めます。

## 自動生成と組み合わせる

[dbt でビルド](/ja/guides/dbt) すると、マニフェストからモデルと列の説明を取り込みます。不足する項目だけをテーブルごとのファイルに追加します。説明が矛盾するとビルドに失敗します。[記述のルール](/ja/reference/project) も参照してください。

## 情報の書き分け

| 対象 | 記録する内容 |
| --- | --- |
| データセット | 名前と概要に加え、貢献者、出典、適用されるライセンスを記載します。 |
| テーブル | 1 行が何を表すかを説明します。テーブル固有の出典やライセンスはそのテーブルに記載します。 |
| 列 | 単位、コードの意味、欠損値の扱い、結合時の注意点を説明します。 |
| キー | 各行を一意に識別できる場合だけ主キーを宣言します。他のテーブルへの参照には外部キーを使います。 |

宣言には [Data Package](https://datapackage.org/standard/data-package/) と [Table Schema](https://datapackage.org/standard/table-schema/) の項目を使います。長い使用例、翻訳、指標の計算方法、元のモデルの説明はプロジェクトの Markdown にまとめます。配布するガイドと添付ファイルをリリースに含め、配布物だけを別の場所にコピーしてリンクを確認します。

## 対象範囲と実際の収録範囲

全国調査でも一部の地域の回答が欠けることがあります。作成者が宣言した調査対象を優先して表示し、実データから求めた地域や期間には「収録範囲」と明記します。標本だけで全体の範囲を確定することはできません。[統計とプレビュー](/ja/reference/profiles) と [結果の出力](/ja/reference/storage) も参照してください。
