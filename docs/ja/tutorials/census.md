---
title: 国勢調査のデータをバージョンで公開する
description: 2 つのテーブルのデータセットを作り、説明を付けて公開し、更新していきます。途中の間違いの直し方も含みます。
---

このチュートリアルでは、3 つの市の人口を公開します。1 回分の国勢調査から始めて、次の調査を足し、列を足し、間違いを元に戻します。終わると、バージョンが 5 つあるデータセットができ、どんな変更が読む人にどう影響するかが分かります。所要時間は 20 分ほどです。

ファイル 1 つだけで試すときは、[はじめての公開](/ja/getting-started)を読んでください。`fdl` と DuckDB は、[インストール](/ja/getting-started#インストール)のとおりに用意します。

## 1. データを用意する

チュートリアル用のフォルダを作り、2 つのファイルを保存します。`cities.csv` は市の一覧です。

```csv
code,name
01100,札幌市
08220,つくば市
47201,那覇市
```

`population.csv` は、2020 年の[国勢調査](https://www.stat.go.jp/data/kokusei/index.html)の人口です。

```csv
code,year,population
01100,2020,1973395
08220,2020,241656
47201,2020,317625
```

## 2. テーブルを取り込む

```sh
mkdir census && cd census
fdl init
fdl add ../cities.csv
fdl add ../population.csv
```

```
created ./datapackage.json
added table main.cities
  code  string
  name  string
added table main.population
  code        string
  year        integer
  population  integer
```

`fdl add` は、自動で決めたことを表示します。テーブルの名前はファイルの名前から決まり、スキーマは `main` です。`code` は文字列になりました。数値にすると、`01100` の先頭の 0 が消えるためです。型が思ったものと違うときは、`--type year=string` のように型を渡して取り込み直します。

## 3. データの意味を書く

列の名前が `population` というだけでは、いつの時点の人口かが読む人に伝わりません。テーブルごとに 1 つのファイルに書きます。次の内容を `docs/cities.fdl.md` に保存します。

```markdown
---
$schema: https://fdl.queria.io/schemas/table/v1.json
table: main.cities
title: 市
primary_key: [code]
columns:
  - name: code
    description: 5 桁の市区町村コード
---
1 行が 1 つの市です。
```

次の内容を `docs/population.fdl.md` に保存します。

```markdown
---
$schema: https://fdl.queria.io/schemas/table/v1.json
table: main.population
title: 人口
primary_key: [code, year]
columns:
  - name: code
    description: 市区町村コード。テーブル cities の code と同じ
  - name: year
    description: 調査の年
  - name: population
    description: その年の 10 月 1 日の人口
---
1 行が、1 つの市の 1 回の調査の人口です。
```

`primary_key` は、行を 1 つに決める列です。FDL はコミットのたびに重複が無いかを確かめます。この後の手順で役に立ちます。

`datapackage.json` の `name` の隣に、言語、題名、ライセンスを足します。

```json
"language": "ja",
"title": "市の人口",
"licenses": ["CC-BY-4.0"]
```

読む人に見える内容を確かめます。

```sh
fdl preview
```

```
table	title	columns	described	guide
main.cities	市	2	1	yes
main.population	人口	3	3	yes
```

## 4. 最初のバージョンを公開する

書き出すフォルダを登録し、残っている作業を確かめます。

```sh
fdl host add
fdl status
```

```
added host default: files in site, read at http://localhost:8000/
no commit here yet
host default: no version yet
changes not committed:
  first commit: 2 tables
```

コミットして公開します。

```sh
fdl commit -m "2020年の国勢調査"
fdl publish
```

```
first commit: 2 tables
01a2b551-65de-74e2-84db-635e6fbb0fcf
pushed 01a2b551-65de-74e2-84db-635e6fbb0fcf to http://localhost:8000/
published 01a2b551-65de-74e2-84db-635e6fbb0fcf as 1.0.0
```

ファイルは `site` に入りました。別のターミナルで次のコマンドを実行し、動かしたままにします。

```sh
fdl serve
```

ブラウザで http://localhost:8000/ を開きます。書いた題名と説明、最初の数行、データを読む SQL が表示されます。

## 5. 読む人と同じ方法で読む

データセットを DuckDB につなぐ文を表示します。

```sh
fdl url --sql
```

```
ATTACH 'x' AS "census" (TYPE iceberg, ENDPOINT 'http://localhost:8000/rest', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
```

`duckdb` を起動し、`INSTALL iceberg; LOAD iceberg;` と上の文を実行します。DuckDB 2 では `endpoint` が非推奨だという警告が出ますが、データセットにはつながります。続けて、2 つのテーブルを結合します。

```sql
SELECT name, year, population
FROM census.main.population JOIN census.main.cities USING (code)
ORDER BY code, year;
```

```
┌──────────┬──────┬────────────┐
│   name   │ year │ population │
├──────────┼──────┼────────────┤
│ 札幌市   │ 2020 │ 1973395    │
│ つくば市 │ 2020 │ 241656     │
│ 那覇市   │ 2020 │ 317625     │
└──────────┴──────┴────────────┘
```

## 6. 次の調査を足す

2025 年の結果を足します。ここでは、スクリプトで起こりがちな間違いとして、同じ行を 2 回足してしまったことにします。

```sh
printf '01100,2025,1961996\n08220,2025,268832\n47201,2025,310705\n' >> ../population.csv
printf '01100,2025,1961996\n08220,2025,268832\n47201,2025,310705\n' >> ../population.csv
fdl add ../population.csv
fdl commit -m "2025年の国勢調査を足す"
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
error: primary keys do not identify rows: correct the data or the declaration
  population: 3 values of (code, year) repeat, in 6 rows, such as (01100, 2025), (08220, 2025), (47201, 2025)
```

主キーの確認で、2025 年の行がどの市にも 2 つあると分かりました。コミットはされていません。ファイルの最後の 3 行を消して、取り込み直します。

```sh
head -n 7 ../population.csv > ../fixed.csv && mv ../fixed.csv ../population.csv
fdl add ../population.csv
fdl commit -m "2025年の国勢調査を足す"
fdl publish
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
patch  main.population: data changed, 3 to 6 rows
01a2b551-7241-7170-8b17-731a8b337584
pushed 01a2b551-7241-7170-8b17-731a8b337584 to http://localhost:8000/
published 01a2b551-7241-7170-8b17-731a8b337584 as 1.0.1
```

データだけが変わったので、バージョンは `1.0.1` です。`1.0.0` のために書いたクエリはそのまま動き、返る行が増えます。

## 7. 列を足す

国勢調査には世帯数もあります。`population.csv` を次の内容に置き換えます。

```csv
code,year,population,households
01100,2020,1973395,969161
08220,2020,241656,110490
47201,2020,317625,144355
01100,2025,1961996,998412
08220,2025,268832,125584
47201,2025,310705,152144
```

```sh
fdl add ../population.csv
fdl commit -m "世帯数を足す"
fdl publish
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
  households  integer
minor  main.population.households: column added
patch  main.population: data changed, still 6 rows
01a2b551-7549-7709-8fbf-30b08ae7ea81
pushed 01a2b551-7549-7709-8fbf-30b08ae7ea81 to http://localhost:8000/
published 01a2b551-7549-7709-8fbf-30b08ae7ea81 as 1.1.0
```

列を足すと、マイナーバージョンが上がります。列を消すか型を変えると、メジャーバージョンが上がって `2.0.0` になります。読む人は、クエリの見直しが要ると分かります。

## 8. 間違いを元に戻す

次に受け取ったファイルに 1 つの市が無く、確かめずに公開してしまったとします。

```sh
grep -v '^47201' ../population.csv > ../bad.csv
fdl add ../bad.csv --name population
fdl commit -m "更新"
fdl publish
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
  households  integer
patch  main.population: data changed, 6 to 4 rows
01a2b551-785e-750d-ac8b-a4cda7a29647
pushed 01a2b551-785e-750d-ac8b-a4cda7a29647 to http://localhost:8000/
published 01a2b551-785e-750d-ac8b-a4cda7a29647 as 1.1.1
```

`6 to 4 rows` と表示され、行が減っています。公開したバージョンは変わらないので、直すときも書き換えません。最後の正しいバージョンの内容を、新しい番号でもう一度公開します。

```sh
fdl restore 1.1.0 -m "1.1.1 で那覇市が抜けた"
fdl publish
```

```
01a2b551-78d0-7433-afc9-b1116065233b
pushed 01a2b551-78d0-7433-afc9-b1116065233b to http://localhost:8000/
published 01a2b551-78d0-7433-afc9-b1116065233b as 1.1.2
```

`fdl restore` は手元のファイルを変えません。正しいファイルを取り込み直し、残っている変更が無いことを確かめます。

```sh
fdl add ../population.csv
fdl status
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
  households  integer
commit 01a2b551-78d0-7433-afc9-b1116065233b  1.1.1 で那覇市が抜けた
host default: published as 1.1.2, the latest
nothing to commit
```

## 9. 履歴を見る

```sh
fdl log
```

```
1.1.2  01a2b551-78d0-7433-afc9-b1116065233b  2026-12-27T02:25:45Z  Alice
    1.1.1 で那覇市が抜けた
1.1.1  01a2b551-785e-750d-ac8b-a4cda7a29647  2026-12-27T02:25:45Z  Alice
    更新
1.1.0  01a2b551-7549-7709-8fbf-30b08ae7ea81  2026-12-27T02:25:44Z  Alice
    世帯数を足す
1.0.1  01a2b551-7241-7170-8b17-731a8b337584  2026-12-27T02:25:43Z  Alice
    2025年の国勢調査を足す
1.0.0  01a2b551-65de-74e2-84db-635e6fbb0fcf  2026-12-27T02:25:40Z  Alice
    2020年の国勢調査
```

どのバージョンも読めます。報告書で `1.0.0` を引用した人は、このバージョンを残している間、同じ 3 行を読めます。

```sh
fdl url 1.0.0 --sql
```

```
ATTACH 'x' AS "census" (TYPE iceberg, ENDPOINT 'http://localhost:8000/rest/01a2b551-65de-74e2-84db-635e6fbb0fcf', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
```

`fdl diff` は、その後に何が変わったかを表示します。

```sh
fdl diff 1.0.0 latest
```

```
minor  main.population.households: column added
patch  main.population: data changed, 3 to 6 rows
```

## 次に読むページ

ここまでは、自分のコンピューターのフォルダに公開しました。インターネットに公開するときに変わるのは、公開先だけです。

- [GitHub Pages で公開する](/ja/guides/github-pages): GitHub のリポジトリだけで公開し、毎日データを更新します
- [公開先](/ja/guides/publishing#公開先): S3 互換ストレージに公開します

説明には、[利用条件](/ja/guides/publishing#ライセンス)、[コードが何を表すか](/ja/guides/publishing#識別子)、[対象の年と地域](/ja/guides/publishing#範囲)も書けます。
