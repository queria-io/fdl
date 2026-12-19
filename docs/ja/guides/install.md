---
title: データセットを取得する
---

データを使うプロジェクトのディレクトリで、[queria.io](/ja/integrations/queria) からコーヒーショップのデータセットを取得し、DuckDB UI を開きます。`fdl init` や `fdl build` は不要です。

```sh
fdl install example/coffee_shop
fdl duckdb --ui
```

`example` は公開者のハンドル、`coffee_shop` はデータセット名です。SQL では公開者名を省き、`データセット名.スキーマ名.テーブル名` の順に書きます。

```sql
SELECT * FROM coffee_shop.main.sales;
```

`fdl install` は、選んだバージョンと参照先を今いるディレクトリの [datapackage.lock](/ja/spec/lock) に記録します。新しいバージョンが公開されても、[更新する](/ja/guides/dependencies)まで同じ版を使います。

次のコマンドを実行する前に、ターミナルで Ctrl+C を押して DuckDB UI を終了します。

## バージョンを指定する

バージョンを省略すると、初回は公開者が指定した既定の版を取得します。既定の版がない場合や特定の版を使う場合は、末尾に `@1.0.0` のようにバージョンを付けます。

同じディレクトリに `1.0.0` を追加します。`coffee_shop` はすでに使っているので、`--as` で SQL 用の別名を付けます。

```sh
fdl install example/coffee_shop@1.0.0 --as cafe
fdl duckdb --ui
```

```sql
SELECT * FROM cafe.main.sales;
```

`fdl update` を実行すると、`coffee_shop` はその時点の既定の版に更新されます。`cafe` は `1.0.0` のままです。

## 取得先を指定する

以下は取得先ごとの例です。試す場合は、別の空のディレクトリでいずれか一つを実行してください。

### 別のレジストリ

`--registry` に[レジストリの URL](/ja/reference/configuration) を指定します。URL とデータセット名は実際のものに置き換えてください。

```sh
fdl install city/population --registry https://registry.example.org
```

### HTTPS URL またはローカルパス

配布用の `datapackage.json` を直接指定すれば、レジストリを経由せずに取得できます。

```sh
fdl install https://fdl.queria.io/examples/coffee_shop/1.0.0/datapackage.json
```

手元にリリースがある場合は、絶対パスか、`./` または `../` で始まる相対パスを指定します。

```sh
fdl install ../releases/coffee_shop/versions/1.0.0/datapackage.json
```

URL やパスで取得した版も固定されます。別の版に切り替えるには [`fdl update` の `--from` オプション](/ja/guides/dependencies)を使います。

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

両方のテーブルで列の並びと型が同じなら、次の SQL で新版に追加された行や、変更後の行を確認できます。

```sql
SELECT * FROM population_v2.main.population
EXCEPT ALL
SELECT * FROM population_v1.main.population;
```

例えば、ある地域の人口が 100 人から 105 人に変わると、105 人の行が返ります。比較の順序を逆にすると、変更前の 100 人の行や削除された行を確認できます。`EXCEPT ALL` は同じ行が複数ある場合も件数の差を残します。

どちらもバージョンを指定したため、[一括更新や個別更新](/ja/guides/dependencies)を実行しても比較する 2 つの版は変わりません。
