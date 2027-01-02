---
title: 国勢調査のデータをバージョンで公開する
description: 2 つのテーブルのデータセットを作り、説明を付けて公開し、更新していきます。途中の間違いの直し方も含みます。
---

このチュートリアルでは、3 つの市の人口を公開します。1 回分の国勢調査から始めて、次の調査を足し、列を足し、間違いを元に戻します。終わると、バージョンが 5 つあるデータセットができ、どんな変更が読む人にどう影響するかが分かります。所要時間は 20 分ほどです。

ファイル 1 つだけで試すときは、[はじめての公開](/ja/getting-started)を読んでください。`fdl` と DuckDB は、[インストール](/ja/getting-started#インストール)のとおりに用意します。

## 1. データを用意する

チュートリアル用のフォルダを作り、2 つのファイルを保存します。どちらも最後の行の末尾に改行を入れます。`cities.csv` は市の一覧です。

```csv
code,name
01100,Sapporo
08220,Tsukuba
47201,Naha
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
export FDL_AUTHOR_NAME=Alice
mkdir census && cd census
fdl init
fdl table add ../cities.csv
fdl table add ../population.csv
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

`fdl table add` は、自動で決めたことを表示します。テーブルの名前はファイルの名前から決まり、スキーマは `main` です。`code` は文字列になりました。数値にすると、`01100` の先頭の 0 が消えるためです。型が思ったものと違うときは、`--replace --type year=string` のように型を渡して取り込み直します。

## 3. データの意味を書く

列の名前が `population` というだけでは、いつの時点の人口かが読む人に伝わりません。テーブルごとに 1 つのファイルに書きます。`census` に `docs` ディレクトリを作り、次の内容を `docs/cities.fdl.md` に保存します。

```markdown
---
$schema: https://fdl.queria.io/schemas/v2/table.json
table: main.cities
title: Cities
primary_key: [code]
columns:
  - name: code
    description: Five-digit code of the municipality
---
Each row is a city.
```

次の内容を `docs/population.fdl.md` に保存します。

```markdown
---
$schema: https://fdl.queria.io/schemas/v2/table.json
table: main.population
title: Population
primary_key: [code, year]
columns:
  - name: code
    description: Code of the municipality, as in the table cities
  - name: year
    description: Year of the census
  - name: population
    description: Residents on October 1 of that year
---
Each row is the population of a city in a census.
```

`primary_key` は、行を 1 つに決める列です。FDL はコミットのたびに重複が無いかを確かめます。この後の手順で役に立ちます。

`datapackage.json` の `name` の隣に、題名とライセンスを足します。

```json
"title": "Population of cities",
"licenses": ["CC-BY-4.0"]
```

題名や説明を日本語で書く場合は、`name` の隣に `"language": "ja"` も追加します。

読む人に見える内容を確かめます。

```sh
fdl check
```

```
document README.md
document docs/cities.fdl.md
document docs/population.fdl.md
table	title	columns	described	guide
main.cities	Cities	2	1	yes
main.population	Population	3	3	yes
descriptions checked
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

公開します。

```sh
fdl publish -m "Census of 2020"
```

```
first commit: 2 tables
pushed 01a2b551-4afb-778f-8d4c-46e6aec6109b to http://localhost:8000/
published 01a2b551-4afb-778f-8d4c-46e6aec6109b as 1.0.0
```

別のターミナルで同じ作業ディレクトリを開き、HTTP Range に対応するサーバーで `site` だけを配信します。ここでは Caddy を使います。

```sh
caddy file-server --root site --listen 127.0.0.1:8000
```

## 5. 読む人と同じ方法で読む

最新版の目録とカタログの固定 URL を確認します。

```sh
fdl url
```

```json
{
  "version": "1.0.0",
  "commit": "01a2b551-4afb-778f-8d4c-46e6aec6109b",
  "manifest": "http://localhost:8000/datapackage-01a2b551-4afb-778f-8d4c-46e6aec6109b.json",
  "catalog": "http://localhost:8000/rest/01a2b551-4afb-778f-8d4c-46e6aec6109b"
}
```

DuckDB を起動し、下の `ENDPOINT` を手元で取得した `catalog` の値に置き換えます。続けて 2 つの表を結合します。

```sql
INSTALL iceberg; LOAD iceberg;
ATTACH 'x' AS "census" (TYPE iceberg, ENDPOINT 'http://localhost:8000/rest/01a2b551-4afb-778f-8d4c-46e6aec6109b', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');

SELECT name, year, population
FROM census.main.population JOIN census.main.cities USING (code)
ORDER BY code, year;
```

```
┌─────────┬───────┬────────────┐
│  name   │ year  │ population │
│ varchar │ int64 │   int64    │
├─────────┼───────┼────────────┤
│ Sapporo │  2020 │    1973395 │
│ Tsukuba │  2020 │     241656 │
│ Naha    │  2020 │     317625 │
└─────────┴───────┴────────────┘
```

## 6. 次の調査を足す

`.quit` で DuckDB を終了します。2025 年の結果を足します。ここでは、スクリプトで起こりがちな間違いとして、同じ行を 2 回足してしまったことにします。

```sh
printf '01100,2025,1961996\n08220,2025,268832\n47201,2025,310705\n' >> ../population.csv
printf '01100,2025,1961996\n08220,2025,268832\n47201,2025,310705\n' >> ../population.csv
fdl table add ../population.csv --replace
fdl publish -m "Add the census of 2025"
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
  rows: 3 -> 9
error: primary keys do not identify rows: correct the data or the declaration
  population: 3 values of (code, year) repeat, in 6 rows, such as (01100, 2025), (08220, 2025), (47201, 2025)
```

主キーの確認で、2025 年の行がどの市にも 2 つあると分かりました。コミットはされていません。ファイルの最後の 3 行を消して、取り込み直します。

```sh
head -n 7 ../population.csv > ../fixed.csv && mv ../fixed.csv ../population.csv
fdl table add ../population.csv --replace
fdl publish -m "Add the census of 2025"
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
  rows: 9 -> 6
patch  main.population: data changed, 3 to 6 rows
pushed 01a2b551-5741-752f-9002-9f078ba070c4 to http://localhost:8000/
published 01a2b551-5741-752f-9002-9f078ba070c4 as 1.0.1
```

データだけが変わったので、バージョンは `1.0.1` です。`1.0.0` のために書いたクエリはそのまま動き、返る行が増えます。

## 7. 列を足す

国勢調査には世帯数もあります。`../population.csv` を次の内容に置き換えます。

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
fdl table add ../population.csv --replace
fdl publish -m "Add households"
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
  households  integer
  rows: 6 -> 6
  added column households (BIGINT)
minor  main.population.households: column added
patch  main.population: data changed, still 6 rows
pushed 01a2b551-5a5c-72e6-b692-301d54b0d858 to http://localhost:8000/
published 01a2b551-5a5c-72e6-b692-301d54b0d858 as 1.1.0
```

列を足すと、マイナーバージョンが上がります。列を消すか型を変えると、メジャーバージョンが上がって `2.0.0` になります。読む人は、クエリの見直しが要ると分かります。

## 8. 間違いを元に戻す

次に受け取ったファイルに 1 つの市が無く、確かめずに公開してしまったとします。

```sh
grep -v '^47201' ../population.csv > ../bad.csv
fdl table add ../bad.csv --name population --replace
fdl publish -m "Update"
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
  households  integer
  rows: 6 -> 4
patch  main.population: data changed, 6 to 4 rows
pushed 01a2b551-5df4-72ef-8d5e-61c30174908d to http://localhost:8000/
published 01a2b551-5df4-72ef-8d5e-61c30174908d as 1.1.1
```

`6 to 4 rows` と表示され、行が減っています。公開したバージョンは変わらないので、直すときも書き換えません。最後の正しいバージョンの内容を、新しい番号でもう一度公開します。

```sh
fdl restore 1.1.0 -m "1.1.1 lost Naha"
fdl publish
```

```
01a2b551-5e6d-74c7-8aaf-6a859373679c
pushed 01a2b551-5e6d-74c7-8aaf-6a859373679c to http://localhost:8000/
published 01a2b551-5e6d-74c7-8aaf-6a859373679c as 1.1.2
```

`fdl restore` で作業中の DuckLake が復元されます。元の CSV は変わりません。正しい CSV を取り込み直し、復元した表と差がないことを確かめます。

```sh
fdl table add ../population.csv --replace
fdl status
```

```
replaced table main.population
  code        string
  year        integer
  population  integer
  households  integer
  rows: 6 -> 6
commit 01a2b551-5e6d-74c7-8aaf-6a859373679c  1.1.1 lost Naha
host default: published as 1.1.2, the latest
nothing to commit
```

## 9. 履歴を見る

```sh
fdl log
```

```
1.1.2  01a2b551-5e6d-74c7-8aaf-6a859373679c  2026-12-27T02:25:38Z
1.1.1  01a2b551-5df4-72ef-8d5e-61c30174908d  2026-12-27T02:25:38Z
1.1.0  01a2b551-5a5c-72e6-b692-301d54b0d858  2026-12-27T02:25:37Z
1.0.1  01a2b551-5741-752f-9002-9f078ba070c4  2026-12-27T02:25:36Z
1.0.0  01a2b551-4afb-778f-8d4c-46e6aec6109b  2026-12-27T02:25:33Z
```

どのバージョンも読めます。報告書で `1.0.0` を引用した人は、このバージョンを残している間、同じ 3 行を読めます。

```sh
fdl url 1.0.0
```

```json
{
  "version": "1.0.0",
  "commit": "01a2b551-4afb-778f-8d4c-46e6aec6109b",
  "manifest": "http://localhost:8000/datapackage-01a2b551-4afb-778f-8d4c-46e6aec6109b.json",
  "catalog": "http://localhost:8000/rest/01a2b551-4afb-778f-8d4c-46e6aec6109b"
}
```

`fdl diff` は、その後に何が変わったかを表示します。

```sh
fdl diff 1.0.0 latest
```

```
minor  main.population.households: column added
patch  main.population: data changed, 3 to 6 rows
```

別のターミナルで Ctrl+C を押して Caddy を停止します。

## 次に読むページ

ここまでは、自分のコンピューターのフォルダに公開しました。インターネットに公開するときに変わるのは、公開先だけです。

- [GitHub Pages で公開する](/ja/guides/github-pages): GitHub のリポジトリだけで公開し、毎日データを更新します
- [公開先](/ja/guides/publishing#公開先): S3 互換ストレージに公開します

説明には、[利用条件](/ja/guides/publishing#ライセンス)、[コードが何を表すか](/ja/guides/publishing#識別子)、[対象の年と地域](/ja/guides/publishing#範囲)も書けます。
