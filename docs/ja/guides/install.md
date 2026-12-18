---
title: データセットを取得する
---

`fdl install` は、今いるディレクトリにデータセットを追加します。`fdl init` は不要です。

## 取得先を指定する

`example/coffee_shop` の `example` は公開者のハンドル、`coffee_shop` はデータセット名です。

```sh
fdl install example/coffee_shop
```

手元のファイルを指定するときは、`./example/coffee_shop/datapackage.json` のように相対パスの先頭に `./` または `../` を付けます。

## バージョンを指定する

[queria.io](/ja/integrations/queria) から特定のバージョンを取得するには、データセット名の末尾に `@バージョン` を付けます。

```sh
fdl install example/coffee_shop@1.0.0
```

バージョンを省略すると、初回は公開者が指定した既定のバージョンを取得します。配布用の `datapackage.json` の HTTPS URL やローカルパスも指定できます。

## 別名を付ける

同名のデータセットを区別するには、`--as` で別名を付けます。次の例は別の空のディレクトリで試してください。

```sh
fdl install example/coffee_shop@1.0.0 --as cafe
fdl duckdb --ui
```

SQL ではデータセット名の代わりに `cafe` を使います。

```sql
SELECT * FROM cafe.main.sales
```

FDL は選んだバージョンと参照先を [datapackage.lock](/ja/spec/lock) に記録します。[依存先を更新](/ja/guides/dependencies)するまで同じバージョンを使えます。

## データセット名が重複したとき

`--as` を省略すると、SQL ではデータセット名を使います。例えば、次の 2 件は公開者が違っても、どちらも `population` になります。

```sh
fdl install tokyo/population
fdl install osaka/population
```

2 件目の取得は次のエラーで止まります。

```text
Error: Dataset name 'population' is already in use by 'tokyo/population'.

Use an alias to install both datasets:
  fdl install osaka/population --as osaka_population
```

`datapackage.lock` は変わりません。大阪のデータセットに未使用の別名を付けて、もう一度実行します。

```sh
fdl install osaka/population --as osaka_population
fdl duckdb --ui
```

東京のテーブルは引き続き `population` で参照できます。両方に `main.population` がある場合、次のように区別します。

```sql
SELECT * FROM population.main.population;
SELECT * FROM osaka_population.main.population;
```

## 同じデータセットのバージョンを比較する

空のディレクトリで、`tokyo/population` の 2 つのバージョンにそれぞれ別名を付けます。

```sh
fdl install tokyo/population@1.0.0 --as population_v1
fdl install tokyo/population@2.0.0 --as population_v2
fdl duckdb --ui
```

両方のテーブルで列の並びと型が同じなら、次の SQL で新版にだけある行を確認できます。

```sql
SELECT * FROM population_v2.main.population
EXCEPT ALL
SELECT * FROM population_v1.main.population;
```

例えば、ある地域の人口が 100 人から 105 人に変わると、105 人の行が返ります。比較の順序を逆にすると、変更前の 100 人の行や削除された行を確認できます。`EXCEPT ALL` は同じ行が複数ある場合も件数の差を残します。

どちらもバージョンを指定したため、[一括更新や個別更新](/ja/guides/dependencies)を実行しても比較する 2 つの版は変わりません。
