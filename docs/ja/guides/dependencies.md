---
title: 依存関係を固定して更新する
description: リリースを固定し、SQL でテーブルを参照してから、訂正を取り込みます。
---

## 一括更新と個別更新

月次レポートには `1.0.0` を残し、日々の分析には公開者が指定した既定のバージョンを使います。空のディレクトリで次の例を試せます。

```sh
fdl install example/coffee_shop@1.0.0 --as monthly
fdl install example/coffee_shop --as daily
fdl install example/coffee_costs
```

| コマンド | 更新するデータセット |
| --- | --- |
| `fdl update` | `daily` と `coffee_costs` |
| `fdl update daily` | `daily` のみ |
| `fdl update monthly` | なし。`monthly` は `1.0.0` に固定 |

例えば、`coffee_shop` の既定のバージョンが `1.0.1` に変わると、`fdl update daily` で `daily` だけが `1.0.1` になります。`monthly` も訂正版に固定するには、更新先を指定します。

```sh
fdl update monthly --from example/coffee_shop@1.0.1
```

## ローカルファイルの更新

URL やローカルパスで取得したデータセットも固定されます。ここからは別の例で、郵便番号の訂正を取り込みます。

配布されたフォルダーを使う場合は、現在のディレクトリに `releases/places/versions/1.0.0/` として置き、最初の `cd ..` を省略します。別のデータセットを使う場合は、目録のパスとテーブル名を読み替えてください。

[リリース 1.0.0 の保存](/ja/guides/share) を終えたら、`places/` から始めます。`places`、`releases` と同じ階層に `report` を作ります。

### インストールしたテーブルを参照する

```sh
cd ..
fdl init report
cd report
fdl install ../releases/places/versions/1.0.0/datapackage.json --as geo
fdl preview
```

表示された URL を開き、SQL エディターで次のクエリを実行します。確認後、ターミナルで Ctrl+C を押して終了します。

```sql
SELECT town FROM geo.main.places WHERE postal_code = '0012345' ORDER BY town;
```

結果は `East` と `West` です。別名の `geo` はこのプロジェクトで、スキーマ名 `main` とテーブル名 `places` は配布元で決めます。`report` に独自のテーブルがなくても SQL を実行できます。

`datapackage.lock` には選んだリリースと `datapackage.json` のハッシュが記録されます。両ファイルをバージョン管理し、検証済みのファイルを保存する `.fdl/` は管理対象から外します。新しい環境でもインストールできるように、配布元のリリースを残してください。

### 郵便番号を訂正する

`../places/data/places.csv` の `0012345,West` を `0012346,West` に書き換えます。`report/` から次のコマンドを実行します。

```sh
cd ../places
fdl build
fdl tag 1.0.1
fdl publish ../releases/places --tag 1.0.1
cd ../report
fdl preview
```

`report` はまだ `1.0.0` を参照しています。プレビューで同じ SQL を実行し、両方の町が返ることを確認したら Ctrl+C で終了します。

### 訂正を取り込む

```sh
fdl update geo --from ../releases/places/versions/1.0.1/datapackage.json
fdl preview
```

同じ SQL を実行し、結果が `East` だけになったことを確認したら Ctrl+C で終了します。`datapackage.lock` の差分を確認してコミットします。検証に失敗するとバージョンは変わりません。配布先のパスとファイルのハッシュを確認して再試行してください。

以前の集計結果を再現するには、保存しておいたリリースを指定します。

```sh
fdl update geo --from ../releases/places/versions/1.0.0/datapackage.json
```

FDL プロジェクトを作らずに直接検索する場合は、利用するバージョンの[目録を DuckDB に接続](/ja/integrations/duckdb)します。
