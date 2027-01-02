---
title: Python で読む
description: Python から固定した入力を読み、既存の接続にも追加できます。
---

[カレンダーを追加したプロジェクト](/ja/using/install)で作業します。`uv tool install` で用意した CLI とプロジェクトの Python 環境は別です。CLI と同じコミットの `fdl-cli` をプロジェクトにもインストールしてください。`FDL_REF` には[インストール時](/ja/introduction/quick-start)と同じコミット SHA を設定します。

```sh
uv venv --python 3.13
uv pip install "git+https://github.com/queria-io/fdl.git@${FDL_REF:?set FDL_REF}"
```

次を `report.py` に保存し、仮想環境の Python で実行してください。

```python
import fdl

with fdl.connect() as db:
    count = db.execute("SELECT count(*) FROM calendar.calendar.day").fetchone()
    print(count[0])  # 26663
```

```sh
.venv/bin/python report.py
```

`fdl.connect()` は固定した入力を検証して接続し、作業中の表を読み書きできる状態にします。既に DuckDB 接続がある場合は、既定の書き込み先を変えずに入力だけを追加できます。

```python
import duckdb
import fdl

with duckdb.connect() as db:
    fdl.attach_inputs(db)
    print(db.sql("SELECT * FROM calendar.calendar.day LIMIT 3").fetchall())
```

自動接続には公開 HTTP(S) の表を使います。依存名が既存のカタログ名と重ならないようにします。[Python API](/ja/reference/python) と [dbt の接続設定](/ja/creating/ducklake)も参照してください。
