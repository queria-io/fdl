---
title: はじめての公開
description: 空のフォルダから CSV ファイルを公開し、DuckDB で読みます。
---

このページでは、CSV ファイルからデータセットを作り、ローカルのフォルダに公開し、読む人と同じように HTTP で読みます。同じコマンドで S3 互換ストレージにも公開できます。[公開する](/ja/guides/publishing#公開先)を見てください。

## インストール

FDL は Linux、macOS、Windows で動きます。[uv](https://docs.astral.sh/uv/) でインストールします。Python 3.11 以降がないときは、uv が用意します。

`FDL_REF` にインストールする開発版の `queria-io/fdl` のコミット SHA を省略せず指定します。

```sh
uv tool install "git+https://github.com/queria-io/fdl.git@${FDL_REF:?set FDL_REF}"
fdl --version
```

uv を使わないときは `pipx install "git+https://github.com/queria-io/fdl.git@${FDL_REF:?set FDL_REF}"` を実行します。依存ライブラリがプロジェクトのものと混ざらないように、FDL は専用の環境にインストールします。

FDL 0.50.x のコマンドを使い続ける場合は `fdl-cli==0.50.2` を指定してください。以前のプレビュー版 `2.0.0rc1` が選ばれるのを避けるため、バージョンを指定しています。CLI のバージョンが変わっても、目録のスキーマ URL は `schemas/v2/` のままです。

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

FDL は DuckLake に取り込んだデータを `tables/` に保存します。`datapackage.json` は変わりません。テーブルは `main.sales` です。名前はファイルの名前から決まり、スキーマは `main` になります。名前、スキーマ、列の型を自分で決めるときは、[テーブル](/ja/guides/publishing#テーブル)を読んでください。

CSV と JSON では DuckDB が全行を調べて型を推論します。後半に初めて現れる文字列や JSON の項目も推論に使うため、大きなファイルほど読み取りに時間がかかります。Parquet ではファイルに記録された型を使います。

CSV で整数候補の列に `00123` のような値があると、FDL は先頭のゼロを残すために文字列として読みます。すべて数字のコードは整数に、小数の金額は浮動小数点数になることがあります。コードや金額を正確に扱うには、取り込み時に列の型を指定します。

```sh
fdl add ../payments.csv --type code=string --type 'amount=DECIMAL(38,2)'
```

## 公開先を登録する

公開先は、データセットを公開する場所です。まず、自分のコンピューターのフォルダを登録します。引数を省くと、データセットのディレクトリの中の `site` になります。

```sh
fdl host add
```

```
added host default: files in site, read at http://localhost:8000/
```

FDL は公開先を `.fdl/config.json` に書き、フォルダを `.gitignore` に足します。インターネットに公開するときは、読む人がファイルを取得する URL を `--url` で渡します。詳しくは[公開先](/ja/guides/publishing#公開先)を読んでください。

## 公開する

公開には作者名が必要です。FDL は `FDL_AUTHOR_NAME`、次に Git の `user.name` を使います。ここでは例として Alice を指定します。

```sh
export FDL_AUTHOR_NAME=Alice
fdl publish -m "First sales"
```

```
warning: datapackage.json/licenses: the dataset has no license
first commit: 1 table
pushed 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 to http://localhost:8000/
published 01a2ab74-24a2-7329-a29c-a9b8f54c74f8 as 1.0.0
```

`fdl publish` はテーブルを変更できないコミットとして固定し、`site` にコピーして Iceberg v3 メタデータを書き、バージョン `1.0.0` を付けてバージョンの一覧に追加します。コミット ID は実行ごとに異なります。

`site` には、読む人に必要なものがすべて入っています。

```
site/
  datapackage.json                              バージョンの一覧
  datapackage-01a2ab74-….json                   コミットの目録
  releases/1.0.0.json
  catalog/01a2ab74-…/main.sales/metadata/
    v1.metadata.json                            Iceberg v3 メタデータ
    snap-1.avro
    data.avro
  rest/                                         Iceberg REST カタログ
  tables/main/sales/341a3399….parquet           行
  assets/eb881200…                              README.md
  commits/01a2ab74-…/recovery.json             書き手の復旧記録
```

## フォルダを配信する

別のターミナルで同じ作業ディレクトリを開き、HTTP Range に対応するサーバーで `site` だけを配信します。ここでは Caddy を使います。

```sh
caddy file-server --root site --listen 127.0.0.1:8000
```

以降のコマンドは元のターミナルの `shop` で実行します。

## DuckDB で読む

`fdl log` は、公開したバージョンとそのコミットを一覧にします。

```sh
fdl log
```

```
1.0.0  01a2ab74-24a2-7329-a29c-a9b8f54c74f8  2026-12-25T00:42:31Z
```

最新版の目録とカタログの固定 URL を確認します。

```sh
fdl url
```

```json
{
  "version": "1.0.0",
  "commit": "01a2ab74-24a2-7329-a29c-a9b8f54c74f8",
  "manifest": "http://localhost:8000/datapackage-01a2ab74-24a2-7329-a29c-a9b8f54c74f8.json",
  "catalog": "http://localhost:8000/rest/01a2ab74-24a2-7329-a29c-a9b8f54c74f8"
}
```

DuckDB を起動し、下の `ENDPOINT` を手元で取得した `catalog` の値に置き換えて実行します。

```sql
INSTALL iceberg; LOAD iceberg;
ATTACH 'x' AS "shop" (TYPE iceberg, ENDPOINT 'http://localhost:8000/rest/01a2ab74-24a2-7329-a29c-a9b8f54c74f8', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');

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
$schema: https://fdl.queria.io/schemas/v2/table.json
table: main.sales
title: Sales
columns:
  - name: amount
    description: Total price including tax
---
Each row represents the sales of one store on one day.
```

```sh
fdl check
```

```
warning: datapackage.json/licenses: the dataset has no license
document README.md
document docs/sales.fdl.md
table	title	columns	described	guide
main.sales	Sales	3	1	yes
descriptions checked
```

公開で何が変わるかを事前に確認します。コミット ID を `id` に保存します。どちらのコマンドも同じ変更を表示します。下の出力例は `fdl diff` のものです。

```sh
id=$(fdl commit -m "Describe the sales table")
fdl diff latest "$id"
```

```
minor  document docs/sales.fdl.md: added
patch  main.sales.amount: description changed
patch  main.sales: title changed
```

`fdl diff` には、`fdl commit` が出力した ID を渡します。前のコミットから変わったところは、`fdl commit` も出力します。この例では文書を追加したためマイナーバージョンになります。タイトルと説明の編集だけならパッチです。

```sh
fdl publish
```

```
pushed 01a2ab74-b108-76e0-8eb6-9311025c0484 to http://localhost:8000/
published 01a2ab74-b108-76e0-8eb6-9311025c0484 as 1.1.0
```

## データを更新する

`sales.csv` に 1 行追加し、ファイルをもう一度取り込みます。`--replace` を指定して表を置き換えます。

```sh
echo "2026-12-02,Ueno,950" >> ../sales.csv
fdl add ../sales.csv --replace
fdl publish -m "Add Ueno on December 2"
```

```
replaced table main.sales
  date    date
  store   string
  amount  integer
  rows: 3 -> 4
warning: datapackage.json/licenses: the dataset has no license
patch  main.sales: data changed, 3 to 4 rows
pushed 01a2ab74-b478-7769-9ffd-311d87e296d5 to http://localhost:8000/
published 01a2ab74-b478-7769-9ffd-311d87e296d5 as 1.1.1
```

変わったのはデータだけなので、パッチバージョンになります。バージョン `1.0.0` は、3 行のまま、それ自身の URL で読めます。

```sh
fdl diff 1.0.0 latest
```

```
minor  document docs/sales.fdl.md: added
patch  main.sales.amount: description changed
patch  main.sales: title changed
patch  main.sales: data changed, 3 to 4 rows
```

## 次に読むページ

- [チュートリアル](/ja/tutorials/census)では、2 つのテーブルを公開し、5 つのバージョンにわたって更新し、間違いを元に戻します
- [公開する](/ja/guides/publishing)は、S3 互換ストレージ、DuckLake で作ったデータセット、定期実行のジョブを扱います
- [GitHub Pages で公開する](/ja/guides/github-pages)では、GitHub Actions で公開のデータセットを毎日更新します
- [バージョン](/ja/guides/versions)は、以前のバージョンへの戻し方とデータの削除を扱います
- [読む](/ja/guides/reading)は、バージョンの固定、説明の読み方、ジオメトリの列を扱います


## 別のプロジェクトで集計する

HTTP サーバーを動かしたまま別の空フォルダで実行します。`fdl install` は公開版を固定します。表はクエリの実行時に読みます。

```sh
fdl init --name report
fdl install http://localhost:8000/ --name inventory
fdl install --frozen
```

次の内容を `build.sql` に保存します。整数の合計は DuckDB で 128 ビット整数になる場合があります。Iceberg に保存できるように DECIMAL に変換します。

```sql
CREATE TABLE totals AS
SELECT sum(amount)::DECIMAL(38,0) AS total FROM inventory.main.sales;
SELECT * FROM totals;
```

```sh
fdl sql build.sql
fdl check
```

別のデータセットでポート 8000 を使う前に、Ctrl+C で Caddy を停止します。
