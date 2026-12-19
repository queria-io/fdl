---
title: 統計とプレビュー
---

FDL は、テーブルごとの統計とサンプル行を「プロファイル」としてコミットに保存します。[カタログ](/ja/reference/catalog)はこの情報を使って、テーブル全体を読み込まずに行数や値の例を表示します。テーブルや列の説明は [datapackage.json](/ja/guides/metadata) から読み取ります。

## 統計を読む

[CSV から作った](/ja/guides/csv) `main.places` のバージョン `1.0.0` を例にします。プロファイルは、リリースの `datapackage.json` と同じディレクトリを基準に `profiles/main/places.json` にあります。

```json
{
  "rows": 2,
  "columns": [
    {
      "name": "postal_code",
      "type": "string",
      "null_count": 0,
      "distinct_count": 1,
      "values": [{"value": "0012345", "count": 2}]
    },
    {
      "name": "town",
      "type": "string",
      "null_count": 0,
      "distinct_count": 2,
      "values": [
        {"value": "East", "count": 1},
        {"value": "West", "count": 1}
      ]
    }
  ],
  "head": [
    {"postal_code": "0012345", "town": "East"},
    {"postal_code": "0012345", "town": "West"}
  ]
}
```

どちらの町も郵便番号が `0012345` なので、`postal_code` の `distinct_count` は 1 です。[訂正版](/ja/guides/dependencies)の `1.0.1` では West の郵便番号が `0012346` に変わり、行数は 2 のまま、郵便番号は 2 種類になります。

| 項目 | 意味 |
| --- | --- |
| `rows` | 削除済みの行を除いたテーブル全体の行数 |
| `null_count` | その列の値が null の行数 |
| `distinct_count` | null を除いた値の種類数 |
| `values` | 値と出現回数の一覧。一部の値だけを載せる場合があります。 |
| `head` | プレビュー用のサンプル行。行順は保証されません。 |

地図用の `geometry` には列名、地物数、範囲、形状の種類、GeoJSON のサンプルを含められます。サンプルや出現回数から元の値がわかるため、プロファイルにもテーブルと同じアクセス制限を適用します。

## カタログでの表示

カタログは選択したコミットやリリースに対応する統計だけを表示します。推定値にはその旨を明記し、未集計の項目は省略します。統計がない場合も、自動で全件を読み込むことはありません。正確な行数を調べるには、対象のテーブルを開いて SQL で集計します。

## 生成と再利用

[`fdl build` と `fdl commit`](/ja/reference/cli#fdl-build) は既定でプロファイルを保存します。`fdl preview` は保存した結果を表示します。

次の例では、最初のコミットから統計とサンプル行を除外し、次のコミットに追加します。

```sh
fdl build --no-profile
fdl profile
fdl commit
fdl preview
```

`fdl profile` は作業中のデータから統計とサンプル行を生成します。この手順を省いても、`fdl commit` が不足分を生成します。以前のコミットとタグは変わりません。統計を追加したデータを配布するには、新しいコミットに[タグを付けて配布](/ja/guides/share)します。

`--no-profile` を付けると、生成済みのプロファイルもそのコミットから除外します。検索索引は別に管理します。`fdl index` で設定済みの索引を生成し、ビルドやコミットで `--no-index` を指定すると索引を除外できます。

FDL はテーブルの状態、列定義、設定、計算方法がすべて一致する場合にプロファイルを再利用します。ファイルごとの統計を使う場合も、削除済みの行は集計から除きます。同じ値が複数のファイルに現れることがあるため、各ファイルの `distinct_count` を単純に足すことはできません。
