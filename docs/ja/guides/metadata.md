---
title: 表と列に説明を付ける
---

[CSV から表を作る](/ja/guides/csv) では、二つの町に同じ郵便番号があります。この番号だけで配達記録を結合すると、件数を二重に数えるおそれがあります。列の説明に注意点を書いておくと、データを受け取った人にも伝わります。

## datapackage.json を編集する

プロジェクトのルートにあるファイルを開きます。SQL で使う名前は維持し、画面に表示する名前を `title` に書きます。以下の例では英語を使っていますが、日本語でも記述できます。

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "places",
  "version": "1.0.0",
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

`fdl build` を実行し、`dist/datapackage.json` を開きます。SQL 名は `main.places` のまま、参照先は Iceberg のメタデータファイル に変わり、`postal_code` の説明が残ります。カタログは表本体をダウンロードせずに注意点を表示できます。

## 表ごとに YAML を書く

データセットの名前と概要、各表の入力ファイル、列名、型は `datapackage.json` に残します。上の例から表と列の表示名・説明を取り出し、`main/places.fdl.yml` に移します。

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

このまま `fdl build` を実行します。FDL は `main/places` を `main.places` に対応付け、列名で説明を結び付けます。入力ファイルは書き換えず、配布用の目録には JSON に直接書いた場合と同じ説明が入ります。

## ガイドも一緒に書く

表の定義と長い説明を一緒に管理する場合は、YAML ファイルに代えて `main/places.fdl.md` を使います。冒頭の二つの `---` の間に同じ YAML を書きます。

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

本文は配布物の `docs/main/places.md` に入ります。表の一覧には短い `description` を使います。利用者は配布用の目録とガイドから説明を読めます。

## 自動生成と組み合わせる

[dbt でビルド](/ja/guides/dbt) すると、マニフェストからモデルと列の説明を取り込みます。不足する項目だけを表ごとのファイルに追加します。説明が矛盾するとビルドに失敗します。[記述のルール](/ja/reference/project) も参照してください。

## 情報の書き分け

| 対象 | 記録する内容 |
| --- | --- |
| データセット | 名前と概要に加え、貢献者、出典、適用されるライセンスを記載します。 |
| 表 | 1 行が何を表すかを説明します。表固有の出典やライセンスはその表に記載します。 |
| 列 | 単位、コードの意味、欠損値の扱い、結合時の注意点を説明します。 |
| キー | 各行を一意に識別できる場合だけ主キーを宣言します。他の表への参照には外部キーを使います。 |

宣言には [Data Package](https://datapackage.org/standard/data-package/) と [Table Schema](https://datapackage.org/standard/table-schema/) の項目を使います。長い使用例、翻訳、指標の計算方法、元のモデルの説明はプロジェクトの Markdown にまとめます。配布するガイドと添付ファイルをリリースに含め、配布物だけを別の場所にコピーしてリンクを確認します。

## 対象範囲と実際の収録範囲

全国調査でも一部の地域の回答が欠けることがあります。作成者が宣言した調査対象を優先して表示し、実データから求めた地域や期間には「収録範囲」と明記します。標本だけで全体の範囲を確定することはできません。[統計とプレビュー](/ja/reference/profiles) と [結果の出力](/ja/reference/storage) も参照してください。
