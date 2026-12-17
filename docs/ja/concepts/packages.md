---
title: パッケージ
---

パッケージは、複数の表と説明を一つの名前でまとめたものです。`coffee_shop` には顧客、商品、注文、売上の表があります。一度のリリースで 4 つの表をまとめて固定します。

## 二つの datapackage.json

- プロジェクトの [datapackage.json](/ja/reference/project) には、`data/orders.csv` や `models/sales.sql` などから表を作る方法を記述します。
- ローカルビルドで生成する [dist/datapackage.json](/ja/spec/) には、完成した表の参照先が記録されます。この目録に売上の行は含まれないため、参照先のファイルも一緒に配布します。

## SQL での表の名前

作成元のプロジェクトでは売上の表を `main.sales` と書きます。レポート用のプロジェクトで `cafe` という名前を付けて[パッケージをインストール](/ja/guides/dependencies)すると、次のように 3 つの名前を並べて同じ表を参照できます。

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC
```

別名の `cafe` はレポート側で決めます。スキーマ名の `main` と表名の `sales` はパッケージ側で定義します。この仕組みにより、[異なるパッケージの表を結合](/ja/guides/join)するときに、同名の表も区別できます。
