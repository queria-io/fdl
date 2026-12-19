---
title: リリースの読み取りと結果の出力
---

リリースの `datapackage.json` は、各テーブルのどの時点のデータを読むかを指定します。ここでは郵便番号で町名を絞り込み、検索結果を CSV に保存します。

## 名前でテーブルを読む

[リリースを配布する](/ja/guides/share)で保存した `places` の `1.0.0` を使います。`releases/` と同じ階層にある分析用ディレクトリで実行します。すでにこのリリースを `geo` として取得していれば、2 行目だけを実行します。

```sh
fdl install ../releases/places/versions/1.0.0/datapackage.json --as geo
fdl duckdb
```

[`fdl duckdb`](/ja/integrations/duckdb) は [datapackage.lock](/ja/spec/lock) に記録したリリースを読み取り専用で接続します。`geo` はこのプロジェクトでの別名、`main.places` はリリース内のテーブル名です。

```sql
SELECT postal_code, town
FROM geo.main.places
WHERE postal_code = '0012345'
ORDER BY town;
```

```text
postal_code  town
0012345      East
0012345      West
```

[訂正版](/ja/guides/dependencies)の `1.0.1` に切り替えて DuckDB を開き直すと、同じ SQL で East だけが返ります。新しいリリースが公開されても、`geo` の参照先を変更するまで `1.0.0` のままです。

## クエリの結果をファイルに保存する

同じ DuckDB の対話シェルで `COPY` を実行します。作業ディレクトリの `towns.csv` に列名と検索結果を書き出します。

```sql
COPY (
  SELECT postal_code, town
  FROM geo.main.places
  WHERE postal_code = '0012345'
  ORDER BY town
) TO 'towns.csv' (FORMAT CSV, HEADER);
```

CSV を開くときは `postal_code` を文字列として読み込むと、先頭のゼロを保てます。別の形式にするには、上の SQL の最終行を次のいずれかに置き換えます。

| 形式 | 最終行 |
| --- | --- |
| Parquet | `) TO 'towns.parquet' (FORMAT PARQUET);` |
| JSON 配列 | `) TO 'towns.json' (FORMAT JSON, ARRAY true);` |

ファイルに出力しても新しいリリースは作られません。後から同じ結果を得るには、SQL と `datapackage.lock` を一緒に保存し、参照先のリリースも残します。

[`fdl preview` のカタログ](/ja/reference/catalog)でも上の `SELECT` を実行できます。SQL エディターは読み取り専用のため、`COPY` は使えません。テーブル全体を CSV にする場合は、カタログのダウンロード機能を使います。

## リリースのファイル構成

[配布先](/ja/spec/storage)の例です。作成者の開発履歴や `.fdl/` は不要です。[`profiles/`](/ja/reference/profiles) は統計を含めた場合にだけあります。

```text
places/versions/1.0.0/
  datapackage.json
  profiles/main/places.json
  tables/main/places/
    metadata/
      00001.metadata.json
    data/
```

目録の `resources` から `name` が `main.places` の項目を選びます。`path` は目録からの相対パスで、この例では `tables/main/places/metadata/00001.metadata.json` です。`hash` はこのメタデータファイルのハッシュです。

読み取りには[目録が指定する Iceberg メタデータ](/ja/spec/)を使います。ディレクトリ内の Parquet ファイルをすべて読むと、置換済みの行や削除済みの行が混ざることがあります。

リモートのリリースを取得した場合、読み取り時にも通信が必要なことがあります。オフラインで使うには、参照先のメタデータ、データファイル、削除情報をすべて手元で読めるようにします。

## Iceberg REST カタログとの併用

FDL はリリースのファイルを直接読むため、Iceberg REST カタログは不要です。他の分析ツールからも同じテーブルを使う場合は、既存のメタデータを登録できるか、形式のバージョンと削除情報に対応しているかを確認します。カタログと実ファイルの読み取り権限は別々に確認してください。

カタログの最新状態はリリースとは独立に変わります。過去の結果を再現するには、リリースの目録がテーブルごとに指定したメタデータを使います。更新元はテーブルごとに一つに決め、[ファイルの削除処理](/ja/spec/storage)から保持中のリリースに必要なファイルをすべて保護します。保護できない場合は保存先を分けます。
