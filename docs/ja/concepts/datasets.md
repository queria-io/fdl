---
title: データセット
---

データセットは、関連する表とその説明を一つの名前でまとめたものです。例えば `coffee_shop` には、顧客、商品、注文、売上の 4 つの表があります。利用者はデータセットを一度インストールすれば、すべての表を SQL で参照できます。

作成者はプロジェクトで表を作り、配布するときにデータと説明をパッケージ化します。FDL は目録に [Data Package](https://datapackage.org/standard/data-package/) 規格を使います。特定のバージョンのデータセットを配布したものを[リリース](/ja/concepts/versioning)と呼びます。

## 二つの datapackage.json

- プロジェクトの [datapackage.json](/ja/reference/project) には、`data/orders.csv` や `models/sales.sql` などから表を作る方法を記述します。
- ローカルビルドで生成する [dist/datapackage.json](/ja/spec/) には、完成した表の参照先が記録されます。この目録に売上の行は含まれないため、参照先のファイルも一緒に配布します。

## SQL での表の名前

作成元のプロジェクトでは売上の表を `main.sales` と書きます。レポート用のプロジェクトで `cafe` という名前を付けて[データセットをインストール](/ja/guides/dependencies)すると、次のように 3 つの名前を並べて同じ表を参照できます。

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC
```

別名の `cafe` はレポート側で決めます。スキーマ名の `main` と表名の `sales` はデータセット側で定義します。この仕組みにより、[異なるデータセットの表を結合](/ja/guides/join)するときに、同名の表も区別できます。
