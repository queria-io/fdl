---
title: オープンデータの公開
---

市が毎月、公共図書館の一覧を公開する例です。住民はブラウザーで図書館の名前や所在地を調べられます。研究者は調査に使った月の一覧を指定して、後から同じ集計を再現できます。

## 市の担当者が初回の一覧を準備する

[CSV からテーブルを作る](/ja/guides/csv)手順で、図書館一覧のプロジェクトを作ります。

```sh
fdl init libraries
cd libraries
```

`libraries/` に `libraries.csv` を保存します。本館も分館も 1 館につき 1 行です。

```csv
library_code,name,district,address
001,中央図書館,北地区,中央町1-1
002,北分館,北地区,北町2-1
003,南分館,南地区,南町3-1
```

図書館コードの先頭のゼロを残すため、`library_code` を文字列として登録します。

```sh
fdl add libraries.csv --table main.libraries --type library_code=string
```

[テーブルと列の説明](/ja/guides/metadata)に、分館の数え方と調査日を記載します。出典と再利用のライセンスも明記します。

## 館数を確認して公開する

```sh
fdl build
fdl preview
```

表示された URL を開き、SQL エディターで地区ごとの館数を元の資料と照合します。

```sql
SELECT district, count(*) AS libraries_count
FROM main.libraries
GROUP BY district
ORDER BY district;
```

サンプルでは北地区が 2 館、南地区が 1 館です。確認したらターミナルで Ctrl+C を押します。

ここでは [queria.io](/ja/integrations/queria) に市の公開者名 `city` で公開します。実際の公開者名に置き換え、[公開先と権限を確認](/ja/guides/registry)してから実行します。

```sh
fdl tag 1.0.0
fdl publish city/libraries --tag 1.0.0
```

`pending` が返った場合はレビュー待ちです。承認と配信が済むと、[市のカタログ](/ja/concepts/catalogs)に図書館一覧が載ります。市のサイトから掲載ページにリンクすれば、住民は FDL をインストールせずに一覧を開けます。

人口統計も別のプロジェクトから `city/population` として公開すれば、同じカタログに並びます。

## 研究者が同じ版を使う

空のディレクトリで、調査に使う版を指定して [DuckDB UI](/ja/integrations/duckdb) を開きます。

```sh
fdl install city/libraries@1.0.0
fdl duckdb --ui
```

取得したデータセットの名前 `libraries` をテーブル名の前に付けます。

```sql
SELECT district, count(*) AS libraries_count
FROM libraries.main.libraries
GROUP BY district
ORDER BY district;
```

分析に使った SQL と [datapackage.lock](/ja/spec/lock) を一緒に保存します。

## 翌月の一覧を公開する

市の担当者は同じプロジェクトで `libraries.csv` と調査日を更新します。列の構成が同じなら、`fdl add` は初回だけです。`fdl build` と `fdl preview` で再び館数を確認し、新しいタグで公開します。

```sh
fdl tag 1.1.0
fdl publish city/libraries --tag 1.1.0
```

訂正するときも新しい版を公開し、以前の版は残します。`1.0.0` を指定した研究者は、[自分で版を切り替える](/ja/guides/dependencies)まで同じ一覧を使えます。
