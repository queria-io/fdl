---
title: dbt
---

既存の dbt モデルで集計した結果を Parquet に書き出し、FDL でデータセットにします。受け取った人は dbt を実行せずに集計結果を使えます。

## dbt の実行環境を確認する

dbt Core、dbt-duckdb、Python の `duckdb` パッケージを使います。`dbt_project.yml` があるディレクトリで `dbt` と `python3` を実行できるようにしてください。

この例では、dbt の接続先をプロジェクト直下の `warehouse.duckdb` に設定し、`town_counts` モデルで `main.town_counts` を作ります。列は[郵便番号ごとに町を数える例](/ja/guides/scripts)と同じく、郵便番号 `postal_code`（文字列）と町の数 `towns`（整数）です。

## モデルの結果を Parquet に書き出す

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

## FDL にスクリプトと出力先を登録する

同じディレクトリに `datapackage.json` を用意します。[`fdl:scripts`](/ja/reference/project#fdlscripts) の `build` に実行するコマンド、`resources` の `path` にスクリプトが生成するファイルを指定します。

```json
{
  "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
  "name": "town_counts",
  "fdl:scripts": {
    "build": "python3 build_dbt.py"
  },
  "resources": [
    {
      "name": "main.town_counts",
      "type": "table",
      "format": "parquet",
      "path": "town_counts.parquet",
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

## ビルドして結果を確認する

```sh
fdl build
fdl preview
```

`fdl build` は `build_dbt.py` を 1 回実行します。スクリプトが `dbt build` を実行し、成功したら集計結果を Parquet に書き出します。FDL はそのファイルを取り込み、列名と型を検証してコミットします。

dbt が失敗すると、スクリプトは書き出し前に停止します。前回の Parquet が残っていても、`fdl build` は取り込まず、前回のコミットを維持します。

`fdl preview` が表示した URL を開き、SQL エディターで集計結果を確認します。

```sql
SELECT postal_code, towns
FROM main.town_counts
ORDER BY postal_code;
```

確認したら、ターミナルで Ctrl+C を押して終了します。

## 保存する前に Parquet を確認する場合

`fdl build` の代わりに、次の手順で実行します。

1. `fdl run build` でスクリプトだけを実行します。成功したら `town_counts.parquet` の内容を確認します。
2. `fdl test` でファイルの列名と型を検証します。dbt のテストは実行しません。
3. `fdl commit` で確認したファイルを取り込み、検証して保存します。

ここで `fdl build` を実行すると、dbt からやり直します。
