---
title: 表と列に説明を付ける
---

[はじめての FDL](/ja/getting-started) では、二つの町に同じ郵便番号があります。この番号だけで配達記録を結合すると、件数を二重に数えるおそれがあります。列の説明に注意点を書いておくと、データを受け取った人にも伝わります。

## datapackage.json を編集する

プロジェクトのルートにあるファイルを開きます。SQL で使う名前は維持し、画面に表示する名前を `title` に書きます。以下の例では英語を使っていますが、日本語でも記述できます。

```json
{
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

`fdl build` を実行し、`dist/datapackage.json` を開きます。SQL 名は `main.places` のまま、参照先は Parquet に変わり、`postal_code` の説明が残ります。カタログは表本体をダウンロードせずに注意点を表示できます。

## 手書きと自動生成を使い分ける

表が少ない場合は `datapackage.json` を直接編集できます。上の例に追加のメタデータファイルは必要ありません。

表が多い場合は、表ごとに説明を管理できます。例えば dbt のマニフェストから列の説明を読み、Markdown から表ごとのガイドを集めるスクリプトをプロジェクトに用意します。`fdl build` の前にスクリプトを実行して、ルートの `datapackage.json` を生成します。表の一覧に載せる短い説明と、ガイドの本文は分けておきます。

項目ごとに編集場所を一つに決めます。例えば `postal_code` の説明を dbt から取得する場合は、モデルの定義で修正します。手書きの概要はスクリプトが上書きするファイルの外に残し、生成後の差分を確認してからビルドします。どちらの方法でも、利用者が読む配布用の目録は同じ形式です。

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
