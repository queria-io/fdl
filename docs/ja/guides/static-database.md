---
title: 静的データベースを作成して配布する
description: 郵便番号の CSV を取り込み、結果を確認して、別のプロジェクトからバージョンを固定して利用します。
---

町域のデータベースを作り、別のプロジェクトにインストールします。POSIX 互換のシェルと、pip を使える Python 環境を用意してください。ストレージの認証情報が必要になるのは、任意のアップロード手順だけです。

## データベースを作る

```sh
pip install fdl-cli
fdl init places
cd places
mkdir -p data
cat > data/places.csv <<'CSV'
postal_code,town
0012345,East
0012345,West
CSV
fdl add data/places.csv --table main.places --type postal_code=string
fdl build
```

`fdl add` は入力元と列の型を `fdl.toml` に記録します。大きなファイルをビルドする前に、列の型を確認してください。郵便番号を数値にすると先頭のゼロが消えます。1つの郵便番号に複数の町域が対応するので、両方の行を残します。

```toml
[package]
name = "places"
version = "1.0.0"

[[tables]]
name = "main.places"
source = "data/places.csv"
format = "csv"

[tables.columns]
postal_code = "string"
town = "string"
```

## 結果を確認する

```sh
fdl sql "SELECT town FROM main.places WHERE postal_code = '0012345' ORDER BY town"
```

```text
town
East
West
```

`East`、`West` の順に表示されます。`fdl preview` を実行し、表示されたローカル URL を開くと、列の型と各行を確認できます。確認したら Ctrl+C で停止します。

## DuckDB で読み取る

次の2つのファイルを `dist/` ディレクトリごとコピーします。

```text
dist/
├── datapackage.json
└── places.parquet
```

`python -m pip install duckdb` で DuckDB をインストールし、`dist/` があるディレクトリで次の Python コードを実行します。ここでは自分で作った信頼できる目次と、小さなファイルの内容を照合してから読みます。ハッシュでファイルの変更は検出できますが、第三者が渡した目次の発行者までは確認できません。

```python
import hashlib
import json
from pathlib import Path

import duckdb

root = Path("dist")
package = json.loads((root / "datapackage.json").read_bytes())
table, = package["resources"]
if table["name"] != "main.places" or table["path"] != "places.parquet":
    raise ValueError("Unexpected table")
path = root / table["path"]
if "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest() != table["hash"]:
    raise ValueError("File digest mismatch")

with duckdb.connect() as db:
    rows = db.execute(
        "SELECT town FROM read_parquet(?) WHERE postal_code = ? ORDER BY town",
        [str(path), "0012345"],
    ).fetchall()
    print(rows)
```

`[('East',), ('West',)]` と表示されます。問い合わせには作成時の設定ファイルもレジストリも不要です。プレビューを停止していても実行できます。

## リリースをアップロードする

ローカルだけで使う場合はこの手順を省略します。例のバケットは自分が管理する配布先に置き換えてください。

```sh
fdl push s3://my-bucket/places/
```

目次の場所は `s3://my-bucket/places/1.0.0/datapackage.json` です。HTTPS で配布する場合はリリースのディレクトリを静的ホストから配信します。目次から各ファイルへの相対パスを保ってください。別のオリジンのブラウザから利用する場合は、読み取り元のオリジンを CORS で許可します。部分取得を使うクライアント向けには HTTP Range を有効にします。全件走査では表全体を転送する場合があります。

## ローカルの依存先を固定する

`places/` の親ディレクトリで実行します。

```sh
fdl init directory
cd directory
fdl install ../places/dist/datapackage.json --as places
fdl sql "SELECT count(*) FROM places.main.places WHERE postal_code = '0012345'"
```

結果は `2` です。`datapackage.lock` は利用側のプロジェクトと一緒に保管します。FDL はインストールしたローカルのリリースを `.fdl/` に保存します。後から結果を再現するには、このコピーを残すか、内容が変わらないリリースを取得できる状態にしておきます。

## 元データを訂正する

`places/data/places.csv` の `East` を `East Park` に変更します。`places/fdl.toml` の `package.version` を `"1.0.1"` に変更し、`places/` で `fdl build` を実行します。最初のリリースをアップロードした場合は同じ配布先に再度 push します。

`directory/` で `SELECT town FROM places.main.places ORDER BY town` を実行すると、引き続き `East` と `West` が返ります。新しいリリースに切り替えるには次を実行します。

```sh
fdl update places --from ../places/dist/datapackage.json
```

同じ SQL で `East Park` と `West` が返ります。検証に失敗した場合は元のロックが有効なままです。元のファイルが失われていれば、ロックが指すリリースを復元してください。ファイルとエラーの扱いは[プロジェクト仕様](/ja/spec/projects)を参照してください。
