---
title: スクリプトで CSV を生成する
---

[前のガイド](/ja/guides/csv)で作った `places.csv` を使い、郵便番号ごとに町の数を集計します。Python で集計結果を `town_counts.csv` に書き出し、FDL にはこのファイルだけを登録します。

## 集計用のプロジェクトを作る

Python 3 の標準ライブラリを使います。プレビューを Ctrl+C で終了し、`places/` から次のコマンドを実行します。

```sh
cd ..
fdl init town_counts
cd town_counts
cp ../places/data/places.csv .
```

## 集計スクリプトを書く

`town_counts/` に次のコードを `count_towns.py` として保存します。元の CSV は 1 行が 1 つの町に対応するので、郵便番号ごとに行数を数えます。

```python
import csv
from collections import Counter

with open("places.csv", encoding="utf-8", newline="") as source:
    counts = Counter(row["postal_code"] for row in csv.DictReader(source))

with open("town_counts.csv", "w", encoding="utf-8", newline="") as output:
    writer = csv.writer(output)
    writer.writerow(["postal_code", "towns"])
    writer.writerows(sorted(counts.items()))
```

## ビルド時にスクリプトを実行する

`town_counts/` の `datapackage.json` を次の内容に置き換えます。[`fdl:scripts`](/ja/reference/project#fdlscripts) の `build` に実行するコマンド、`resources` の `path` に生成先のファイル名を指定します。Python 3 を `python` で起動する環境では、`python3` を `python` に変更してください。

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "town_counts",
  "fdl:scripts": {
    "build": "python3 count_towns.py"
  },
  "resources": [
    {
      "name": "main.town_counts",
      "type": "table",
      "format": "csv",
      "path": "town_counts.csv",
      "schema": {
        "fields": [
          {"name": "postal_code", "type": "string"},
          {"name": "towns", "type": "integer"}
        ]
      }
    }
  ]
}
```

FDL はプロジェクト直下で OS のシェルを使ってコマンドを実行します。他の人が作ったプロジェクトでは、ビルド前にコマンドとスクリプトを確認してください。

```sh
fdl build
fdl preview
```

`fdl build` は `count_towns.py` を 1 回実行し、生成した CSV を読み込みます。列名と型の検証に成功すると、`main.town_counts` を手元にコミットします。元の `places.csv` とスクリプトは配布物に含まれません。

`fdl preview` が表示した URL を開き、SQL エディターで次のクエリを実行します。

```sql
SELECT postal_code, towns
FROM main.town_counts
ORDER BY postal_code;
```

前のガイドの CSV では East と West が同じ郵便番号なので、結果は 1 行です。

| postal_code | towns |
| --- | ---: |
| `0012345` | 2 |

確認したらターミナルで Ctrl+C を押します。

## コミットの前に CSV を確認するには

生成したファイルを自分で確認したい場合は、`fdl build` の代わりに次の手順を使います。

1. `fdl run build` でスクリプトだけを実行します。
2. `town_counts.csv` の内容を確認します。コミットせずに列名と型を検証するには `fdl test` を使います。
3. `fdl commit` で確認した CSV を取り込み、検証して保存します。

`fdl test` と `fdl commit` はスクリプトを実行しません。独自の `test` スクリプトを定義した場合は、`fdl run test` で実行します。

[dbt で Parquet を生成する例](/ja/integrations/dbt)もあります。
