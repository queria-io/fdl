---
title: はじめての公開
description: 空のフォルダから CSV ファイルを公開し、DuckDB で読みます。
---

このページでは、CSV ファイルからデータセットを作り、ローカルのフォルダに公開し、読む人と同じように HTTP で読みます。同じコマンドで S3 互換ストレージにも公開できます。[公開する](/ja/guides/publishing#公開先)を見てください。

## インストール

FDL 2 はプレビューです。Linux（glibc 2.35 以降）と macOS の、x86_64 と ARM で動きます。[uv](https://docs.astral.sh/uv/) でインストールします。

```sh
uv tool install --prerelease allow fdl-cli
fdl --version
```

Windows では、[WSL](https://learn.microsoft.com/ja-jp/windows/wsl/install) の Ubuntu 22.04 以降で、同じコマンドを使ってインストールします。

uv を使わないときは、タグが `cli-v` で始まる[リリース](https://github.com/queria-io/fdl/releases)から自分のマシン用のアーカイブをダウンロードして展開し、`fdl` を `PATH` に置きます。

このページの手順には `2.0.0-alpha.8` 以降が必要です。

このページでは、結果を読むために [DuckDB CLI](https://duckdb.org/) 1.5 以降を使います。

## データセットを作る

空のフォルダに次の内容を `sales.csv` として保存します。最後の行の末尾にも改行を入れます。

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
added table main.sales
  date    date
  store   string
  amount  integer
```

FDL は、行を `tables/` の下の Parquet ファイルにコピーし、テーブルとその列を `datapackage.json` に書きます。テーブルは `main.sales` です。名前はファイルの名前から決まり、スキーマは `main` になります。名前、スキーマ、列の型を自分で決めるときは、[テーブル](/ja/guides/publishing#テーブル)を読んでください。

## 公開先を登録する

公開先は、データセットを公開する場所です。まず、自分のコンピューターのフォルダを登録します。引数を省くと、データセットのディレクトリの中の `site` になります。

```sh
fdl host add
```

```
added host default: files in site, read at http://localhost:8000/
```

FDL は公開先を `datapackage.json` に書き、フォルダを `.gitignore` に足します。インターネットに公開するときは、読む人がファイルを取得する URL を `--url` で渡します。詳しくは[公開先](/ja/guides/publishing#公開先)を読んでください。

## コミットして公開する

コミットには作者名が必要です。FDL は `FDL_AUTHOR_NAME`、次に Git の `user.name` を使います。ここでは例として Alice を指定します。

```sh
export FDL_AUTHOR_NAME=Alice
fdl commit -m "First sales"
fdl publish
```

```
warning: datapackage.json/licenses: the dataset has no license
first commit: 1 table
01a2ab74-24a2-7329-a29c-a9b8f54c74f8
pushed 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 to http://localhost:8000/
published 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 as 1.0.0
```

- `fdl commit` はテーブルを固定し、コミットの ID を出力します。ID は実行ごとに異なります
- `fdl publish` は、コミットを `site` にコピーし、テーブルの Iceberg メタデータを書きます。続けて、コミットにバージョン `1.0.0` を付け、バージョンの一覧に追加します

`site` には、読む人に必要なものがすべて入っています。

```
site/
  index.html                                    データセットのページ
  datapackage.json                              バージョンの一覧
  releases/1.0.0.json
  commits/01a2ab74-….json                       コミットの目録
  catalog/01a2ab74-…/main.sales/metadata/
    v1.metadata.json                            Iceberg メタデータ
    snap-1.avro
    data.avro
  rest/                                         Iceberg REST カタログ
  tables/sales/341a3399….parquet                行
  assets/eb881200…                              README.md
  profiles/2386f23f….json                       テーブルの要約
```

## フォルダを配信する

読む人は公開先の URL から HTTP でファイルを取得します。別のターミナルで同じ `shop` ディレクトリに移動します。次のコマンドを実行したままにして、ファイルを HTTP で配信します。

```sh
fdl serve
```

ブラウザで http://localhost:8000/ を開くと、データセットの説明のページが表示されます。

以降のコマンドは元のターミナルの `shop` で実行します。

## DuckDB で読む

`fdl log` は、公開したバージョンとそのコミットを一覧にします。

```sh
fdl log
```

```
1.0.0  01a2ab74-24a2-7329-a29c-a9b8f54c74f8  2026-12-25T00:42:31Z  Alice
    First sales
```

`fdl url --sql` は、最新のバージョンを DuckDB で読む文を出力します。

```sh
fdl url --sql
```

```
ATTACH 'x' AS "shop" (TYPE iceberg, ENDPOINT 'http://localhost:8000/rest', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
```

`duckdb` を起動し、次のように iceberg 拡張を読み込んで、出力された文を実行します。DuckDB 2 では `endpoint` が非推奨だという警告が出ます。クエリは 3 行を返します。

```sql
INSTALL iceberg; LOAD iceberg;
ATTACH 'x' AS "shop" (TYPE iceberg, ENDPOINT 'http://localhost:8000/rest', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');

SELECT * FROM shop.main.sales ORDER BY date, store;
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

テーブルの説明で、列の意味を読む人に伝えます。`.quit` で DuckDB を終了します。データセットのディレクトリに `docs` を作り、次の内容を `docs/sales.fdl.md` に保存します。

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
warning: datapackage.json/licenses: the dataset has no license
table	title	columns	described	guide
main.sales	Sales	3	1	yes
```

公開で何が変わるかを事前に確認します。コミット ID を `id` に保存します。どちらのコマンドも同じ変更を表示します。下の出力例は `fdl diff` のものです。

```sh
id=$(fdl commit -m "Describe the sales table")
fdl diff latest "$id"
```

```
minor  document docs/sales.fdl.md: added
minor  main.sales.amount: description changed
minor  main.sales: title changed
```

`fdl diff` には、`fdl commit` が出力した ID を渡します。前のコミットから変わったところは、`fdl commit` も出力します。説明の変更はマイナーバージョンになります。

```sh
fdl publish
```

```
pushed 01a2ab74-b108-76e0-8eb6-9311025c0484 to http://localhost:8000/
published 01a2ab74-b108-76e0-8eb6-9311025c0484 as 1.1.0
```

## データを更新する

`sales.csv` に 1 行追加し、ファイルをもう一度取り込みます。`fdl add` はテーブルを置き換えます。

```sh
echo "2026-12-02,Ueno,950" >> ../sales.csv
fdl add ../sales.csv
fdl commit -m "Add Ueno on December 2"
fdl publish
```

```
replaced table main.sales
  date    date
  store   string
  amount  integer
warning: datapackage.json/licenses: the dataset has no license
patch  main.sales: data changed, 3 to 4 rows
01a2ab74-b478-7769-9ffd-311d87e296d5
pushed 01a2ab74-b478-7769-9ffd-311d87e296d5 to http://localhost:8000/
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

別のデータセットでポート 8000 を使う前に、Ctrl+C で `fdl serve` を停止します。

## 次に読むページ

- [チュートリアル](/ja/tutorials/census)では、2 つのテーブルを公開し、5 つのバージョンにわたって更新し、間違いを元に戻します
- [公開する](/ja/guides/publishing)は、S3 互換ストレージ、DuckLake で作ったデータセット、定期実行のジョブを扱います
- [GitHub Pages で公開する](/ja/guides/github-pages)では、GitHub Actions で公開のデータセットを毎日更新します
- [バージョン](/ja/guides/versions)は、以前のバージョンへの戻し方とデータの削除を扱います
- [読む](/ja/guides/reading)は、バージョンの固定、説明の読み方、ジオメトリの列を扱います
