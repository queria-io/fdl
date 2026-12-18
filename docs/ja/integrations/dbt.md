---
title: dbt
---

既存の dbt プロジェクトでモデルを実行し、結果を Parquet に書き出します。FDL は [`fdl:scripts`](/ja/guides/scripts) で指定したコマンドを呼び出し、`resources` にあるファイルを取り込みます。

ここでは dbt Core、dbt-duckdb、Python の duckdb を使います。プロジェクト直下の `warehouse.duckdb` に `main.town_counts` を作る設定で、郵便番号は文字列、町名の件数は整数とします。

## モデルの結果を書き出す

`dbt_project.yml` と同じディレクトリに `build_dbt.py` を保存します。

```python
from subprocess import run

import duckdb

run(["dbt", "build", "--select", "+town_counts"], check=True)
with duckdb.connect("warehouse.duckdb", read_only=True) as db:
    db.execute("""
        COPY (SELECT postal_code, towns FROM main.town_counts)
        TO 'town_counts.parquet' (FORMAT PARQUET)
    """)
```

同じディレクトリに `datapackage.json` を用意します。

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "town_counts",
  "fdl:scripts": {
    "build": "python build_dbt.py"
  },
  "resources": [
    {
      "name": "main.town_counts",
      "type": "table",
      "format": "parquet",
      "path": "town_counts.parquet",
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

```sh
fdl build
fdl preview
```

dbt が失敗すると、スクリプトは書き出し前に停止し、FDL は前回のコミットを維持します。dbt の設定や認証情報は配布物に含めません。
