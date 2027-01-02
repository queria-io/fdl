---
title: Python で読む
description: Python から固定した入力を読み、既存の接続にも追加できます。
---

[カレンダーを追加したプロジェクト](/ja/using/install)で作業します。`uv tool install` で用意した CLI とプロジェクトの Python 環境は別です。プロジェクトにも同じ版をインストールします。

```sh
uv venv --python 3.13
uv pip install 'fdl-cli==0.56.0'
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

依存名が既存のカタログ名と重ならないようにします。[Python API](/ja/reference/python) と [dbt の接続設定](/ja/creating/ducklake)も参照してください。

## 非公開の表を読む

[認証の手順](/ja/publishing/authentication)に従って `shop` を追加し、Python を実行するときも `FDL_DEP_SHOP_TOKEN` または対象 URL の認証設定を用意します。直接読み取りに対応した `fdl-cli` を Python 環境にインストールしてください。上の公開データ用の 0.56.0 では直接読めません。

```python
import fdl

with fdl.connect() as db:
    print(db.execute("SELECT sum(amount) FROM shop.main.sales").fetchone())
```

既存の接続に `fdl.attach_inputs(db)` で追加した場合も、その接続で同じ SQL を実行できます。非公開の表は読み取り専用のビューです。認証情報は SQL に書く必要がありません。
