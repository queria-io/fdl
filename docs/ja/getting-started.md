---
title: はじめての公開
description: 空のフォルダから CSV ファイルを公開し、DuckDB で読みます。
---

このページでは、CSV ファイルからデータセットを作り、ローカルのフォルダに公開し、読む人と同じように HTTP で読みます。同じコマンドで S3 互換ストレージにも公開できます。[公開する](/ja/guides/publishing#公開先)を見てください。

## インストール

FDL 2 はプレビューです。タグが `cli-v` で始まる[リリース](https://github.com/queria-io/fdl/releases)に、Linux（x86_64、glibc 2.35 以降）と macOS（Apple シリコン）のバイナリがあります。自分のマシン用のアーカイブをダウンロードして展開し、`fdl` を `PATH` に置きます。

```sh
tar -xzf fdl-aarch64-apple-darwin.tar.gz
./fdl --version
```

このページの手順には `2.0.0-alpha.4` 以降が必要です。そのバージョンのリリースが無い場合は、ソースからビルドします。リポジトリをクローンして `v2` ブランチをチェックアウトし、`cargo build --release -p fdl` を実行してください。バイナリは `target/release/fdl` です。

このページでは、結果を読むために [DuckDB](https://duckdb.org/) 1.5 以降を、フォルダを配信するために Node.js を使います。

## データセットを作る

次の内容を `sales.csv` として保存します。

```csv
date,store,amount
2026-12-01,Shibuya,1200
2026-12-01,Ueno,800
2026-12-02,Shibuya,1500
```

その隣に、データセットのディレクトリを作ります。

```sh
mkdir shop && cd shop
fdl init
```

```
created ./datapackage.json
```

`fdl init` は 3 つのファイルを書きます。`datapackage.json` はデータセットのソースで、名前と変わらない ID を持ちます。`README.md` は、読む人がデータと一緒に受け取るガイドです。`.gitignore` は `.fdl/` と `tables/` をバージョン管理の対象から外します。

## テーブルを追加する

```sh
fdl add ../sales.csv
```

```
added table sales
```

FDL は、行を `tables/` の下の Parquet ファイルにコピーし、テーブルとその列を `datapackage.json` に書きます。テーブルは `main.sales` です。

## 公開先を書く

公開先は、データセットを公開する場所です。`datapackage.json` の `name` と同じ階層に追加します。

```json
"fdl:publish": {
  "local": { "url": "http://localhost:8000/", "store": "../site" }
}
```

`store` は FDL がファイルを書く場所、`url` は読む人がファイルを取得する場所です。

## commit・push・publish

```sh
fdl commit -m "First sales"
fdl push
fdl publish
```

```
01a2ab74-24a2-7329-a29c-a9b8f54c74f8
pushed 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 to http://localhost:8000/
published 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 as 1.0.0
```

- `fdl commit` はテーブルを固定し、コミットの ID を出力します。ID は実行ごとに異なります
- `fdl push` は、コミットを `../site` にコピーし、テーブルの Iceberg メタデータを書きます
- `fdl publish` は、コミットにバージョン `1.0.0` を付け、バージョンの一覧に追加します

`../site` には、読む人に必要なものがすべて入っています。

```
site/
  datapackage.json                              バージョンの一覧
  releases/1.0.0.json
  commits/01a2ab74-….json                       コミットの目録
  catalog/01a2ab74-…/main.sales/metadata/
    v1.metadata.json                            Iceberg メタデータ
    snap-1.avro
    data.avro
  tables/sales/01a2ab73-….parquet               行
  assets/eb881200…                              README.md
  profiles/2386f23f….json                       テーブルの要約
```

## フォルダを配信する

読む人は、HTTP の Range リクエストでファイルを取得します。フォルダを、公開先に書いた URL で配信します。

```sh
npx http-server ../site -p 8000 --cors
```

これを動かしたまま、次の手順は別のターミナルで実行します。

## DuckDB で読む

バージョンの一覧に、バージョンとそのコミットがあります。

```sql
SELECT r."fdl:version" AS version, r."fdl:commit" AS commit
FROM (SELECT unnest(resources) AS r FROM read_json('http://localhost:8000/datapackage.json'));
```

```
┌─────────┬──────────────────────────────────────┐
│ version │                commit                │
│ varchar │                 uuid                 │
├─────────┼──────────────────────────────────────┤
│ 1.0.0   │ 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 │
└─────────┴──────────────────────────────────────┘
```

iceberg 拡張でテーブルを読みます。URL には自分のコミット ID を入れてください。

```sql
INSTALL iceberg; LOAD iceberg;

SELECT * FROM iceberg_scan('http://localhost:8000/catalog/01a2ab74-24a2-7329-a29c-a9b8f54c74f8/main.sales/metadata/v1.metadata.json')
ORDER BY date, store;
```

```
┌────────────┬─────────┬────────┐
│    date    │  store  │ amount │
│    date    │ varchar │ int64  │
├────────────┼─────────┼────────┤
│ 2026-12-01 │ Shibuya │   1200 │
│ 2026-12-01 │ Ueno    │    800 │
│ 2026-12-02 │ Shibuya │   1500 │
└────────────┴─────────┴────────┘
```

## テーブルを説明する

読む人には列と型が見えますが、その意味は見えません。データセットのディレクトリに `docs/sales.fdl.md` を作ります。

```markdown
---
$schema: https://fdl.queria.io/schemas/table/v1.json
table: main.sales
title: Sales
columns:
  - name: amount
    description: Total price including tax
---
Each row represents the sales of one store on one day.
```

```sh
fdl preview
```

```
table	title	columns	described	guide
main.sales	Sales	3	1	yes
```

コミットし、公開する前に、公開で変わる内容を確認します。

```sh
fdl commit -m "Describe the sales table"
fdl diff latest 01a2ab74-b108-76e0-8eb6-9311025c0484
```

```
minor  document docs/sales.fdl.md: added
minor  main.sales.amount: description changed
minor  main.sales: title changed
```

`fdl diff` には、`fdl commit` が出力した ID を渡します。説明の変更はマイナーバージョンになります。

```sh
fdl push
fdl publish
```

```
published 01a2ab74-b108-76e0-8eb6-9311025c0484 as 1.1.0
```

## データを更新する

`sales.csv` に 1 行追加し、ファイルをもう一度取り込みます。`fdl add` はテーブルを置き換えます。

```sh
echo "2026-12-02,Ueno,950" >> ../sales.csv
fdl add ../sales.csv
fdl commit -m "Add Ueno on December 2"
fdl push
fdl publish
```

```
published 01a2ab74-b478-7769-9ffd-311d87e296d5 as 1.1.1
```

変わったのはデータだけなので、パッチバージョンになります。バージョン `1.0.0` は、3 行のまま、それ自身の URL で読めます。

```sh
fdl diff 1.0.0 latest
```

```
minor  document docs/sales.fdl.md: added
minor  main.sales.amount: description changed
minor  main.sales: title changed
patch  main.sales: data changed, 3 to 4 rows
```

## 次に読むページ

- [公開する](/ja/guides/publishing)は、S3 互換ストレージ、DuckLake で作ったデータセット、定期実行のジョブを扱います
- [バージョン](/ja/guides/versions)は、以前のバージョンへの戻し方とデータの削除を扱います
- [読む](/ja/guides/reading)は、S3 互換ストレージの公開先が配信するカタログを扱います。このカタログを使うと、DuckDB は 1 つの URL で最新のバージョンを ATTACH できます
