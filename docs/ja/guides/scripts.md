---
title: スクリプトで CSV を生成する
---

[町名の CSV](/ja/guides/csv) から郵便番号ごとに町名を数え、集計結果だけを配布します。Python 3 の標準ライブラリを使います。

## 集計する

`fdl init town_counts` でプロジェクトを作ります。`town_counts/` に入力ファイル `places.csv` をコピーし、次のコードを `count_towns.py` として保存します。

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

`town_counts/datapackage.json` を次の内容に置き換えます。環境に合わせて `python` を `python3` に変更してください。

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "town_counts",
  "fdl:scripts": {
    "build": "python count_towns.py"
  },
  "resources": [
    {
      "name": "main.town_counts",
      "type": "table",
      "format": "csv",
      "path": "town_counts.csv",
      "schema": {
        "fields": [
          {
            "name": "postal_code",
            "type": "string"
          },
          {
            "name": "towns",
            "type": "integer"
          }
        ]
      }
    }
  ]
}
```

## 実行する

FDL はプロジェクト直下で OS のシェルを使ってコマンドを実行します。実行前にスクリプトの内容を確認してください。

```sh
cd town_counts
fdl run build
```

`fdl run build` はスクリプトだけを実行します。`town_counts.csv` に `0012345,2` があることを確認します。コミットは作成されません。

```sh
fdl build
fdl preview
```

`fdl build` は依存先を確認し、同じスクリプトを再実行します。出力を取り込み、検証に成功したらコミットします。通常はこの手順だけで十分です。スクリプトは配布用の JSON に含まれません。

`test` というスクリプトを追加した場合は `fdl run test` で実行します。`fdl test` は宣言された出力を検証します。どのスクリプトも呼び出しません。

[dbt で Parquet を生成する例](/ja/integrations/dbt)もあります。
