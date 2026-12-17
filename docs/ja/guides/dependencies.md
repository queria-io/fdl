---
title: 依存関係を固定して更新する
description: リリースを固定し、SQL でテーブルを参照してから、訂正を取り込みます。
---

配布されたフォルダーから始める場合は、現在のディレクトリの下に `releases/places/1.0.0/` として置き、最初の `cd ..` を省略します。別のデータセットを使う場合は目録のパスと表名を読み替えてください。

[リリース 1.0.0 の保存](/ja/guides/share) を終えたら、`places/` から始めます。`places`、`releases` と同じ階層に `report` を作ります。

## インストールしたテーブルを参照する

```sh
cd ..
fdl init report
cd report
fdl install ../releases/places/1.0.0/datapackage.json --as geo
fdl preview
```

表示された URL を開き、SQL エディターで次のクエリを実行します。確認後はターミナルで Ctrl+C を押してプレビューを終了します。

```sql
SELECT town FROM geo.main.places WHERE postal_code = '0012345' ORDER BY town;
```

結果は `East` と `West` です。`geo` はこのプロジェクトで付けた別名です。スキーマ名 `main` とテーブル名 `places` はリリース側で決まっています。`report` 自身にテーブルがなくても、すぐに SQL を実行できます。

`datapackage.lock` を `datapackage.json` と一緒にバージョン管理します。ロックファイルには選択したリリースと `datapackage.json` のハッシュが記録されます。検証済みのローカルファイルは `.fdl/` に保存されます。このディレクトリはバージョン管理から除外します。新しい環境でインストールできるように、配布元のリリースを残してください。

## 郵便番号を訂正する

`../places/datapackage.json` の最上位の `version` を `"1.0.1"` に変更します。`../places/data/places.csv` の `0012345,West` を `0012346,West` に書き換えます。`report/` から次のコマンドを実行します。

```sh
cd ../places
fdl build
fdl push ../releases/places
cd ../report
fdl preview
```

プレビューで同じ SQL を実行し、Ctrl+C で終了します。引き続き両方の町が返ります。`report` が参照するリリースは `1.0.0` に固定されています。

## 訂正を取り込む

```sh
fdl update geo --from ../releases/places/1.0.1/datapackage.json
fdl preview
```

プレビューで同じ SQL を実行し、Ctrl+C で終了します。結果は `East` だけになります。`datapackage.lock` の差分を確認してコミットします。検証に失敗した場合は更新前のバージョンが維持されます。配布先のパスとファイルのハッシュを確認してから再試行してください。

以前の集計結果を再現するには、保存しておいたリリースを指定します。

```sh
fdl update geo --from ../releases/places/1.0.0/datapackage.json
```

FDL プロジェクトを作らずに直接検索する場合は、利用するバージョンの[目録を DuckDB に接続](/ja/integrations/duckdb)します。
