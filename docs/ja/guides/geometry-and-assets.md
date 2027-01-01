---
title: ジオメトリ列とファイルを参照する列
description: テーブルの行ごとに位置とファイルを公開します。
---

公園の入り口の位置と、道順を書いたテキストファイルを公開します。FDL、DuckDB 2.0 の CLI、`shasum` を用意し、空のフォルダから始めます。

Git の `user.name` を設定していない場合は、環境変数 `FDL_AUTHOR_NAME` に公開する名前を設定します。

## ファイルを用意する

ファイルを参照する列（asset）には、ファイルの SHA-256 ハッシュを小文字の 16 進数で入れます。ハッシュに拡張子を付けた名前で、ファイルを `data/assets/` に置きます。次の手順でもハッシュを使うので、同じシェルで作業を続けます。

```sh
mkdir parks && cd parks
fdl init
mkdir -p data/assets
echo 'Use the north gate.' > directions.txt
hash=$(shasum -a 256 directions.txt | cut -d ' ' -f 1)
cp directions.txt "data/assets/$hash.txt"
```

## ジオメトリ列を作る

位置を Parquet の `GEOMETRY` 列に書き込みます。2 列目には道順のファイルのハッシュを入れます。

```sh
duckdb -c "
COPY (SELECT 'POINT (1 2)'::GEOMETRY AS shape, '$hash' AS directions)
TO 'entrances.parquet' (FORMAT PARQUET, GEOPARQUET_VERSION 'BOTH');
"
fdl table add entrances.parquet
```

`fdl table add` は `shape` の型を `any` と表示します。Iceberg には `geometry` 型として記録します。FDL は `fdl table add` や DuckLake から取り込んだ最上位のジオメトリ列を Iceberg v3 の geometry として公開します。座標参照系（CRS）は Parquet の `GEOMETRY` 注釈から読み取り、座標はそのまま使います。既定の CRS は `OGC:CRS84`（経度、緯度）です。同じ列にはすべてのファイルで同じ CRS を使います。

## ファイルを参照する列を指定して公開する

`parks` に次の内容を `entrances.fdl.yml` として保存します。

```yaml
table: main.entrances
columns:
  - name: directions
    asset: true
```

```sh
fdl host add site --url http://localhost:8471/
fdl commit
fdl publish
cat "site/assets/$hash"
```

最後のコマンドで `Use the north gate.` と表示されます。読む人は、公開先の URL の下の `assets/<hash>` からファイルを取得できます。コミットの目録にはファイルごとに 1 件ずつ、`fdl:role` が `asset` のリソースが入ります。`fdl:about` にはファイルを参照するテーブルが並びます。

`fdl commit` は新しいファイルのハッシュを照合します。どの行からも参照されていないファイルは対象外です。前のコミットにあるファイルは再利用できます。新しいファイルが見つからないとコミットは停止します。

## 点を読み取る

公開ディレクトリを Range リクエストに対応した HTTP サーバーで配信します。

別のターミナルで DuckDB を開き、次の SQL を実行します。

```sql
-- <commit> に fdl url が返す ID を入れます。
INSTALL spatial; LOAD spatial;
INSTALL iceberg; LOAD iceberg;
ATTACH 'x' AS parks (TYPE iceberg, ENDPOINT 'http://localhost:8471/rest/<commit>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
SELECT ST_AsText(shape), directions FROM parks.main.entrances;
```

結果に `POINT (1 2)` とファイルのハッシュが表示されます。最初のターミナルで Ctrl+C を押してサーバーを停止します。
