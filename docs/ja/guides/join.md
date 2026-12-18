---
title: データセットを結合する
---

[依存関係の管理](/ja/guides/dependencies) の最後で `geo` を `1.0.0` に戻した状態で、`report/` から始めます。町ごとの配達数を別のデータセットにまとめます。

```sh
cd ..
fdl init deliveries
cd deliveries
printf 'town,items\nEast,4\nWest,7\n' > totals.csv
fdl add totals.csv --table main.totals --type items=integer
fdl build
fdl tag 1.0.0
fdl publish ../releases/deliveries --tag 1.0.0
cd ../report
fdl install ../releases/deliveries/versions/1.0.0/datapackage.json --as orders
fdl preview
```

データセットは別名で指定します。この例では町名が一意なので、町名で結合します。郵便番号は複数の町で共通のため、結合に使うと配達数を二重に数えるおそれがあります。

表示された URL を開き、SQL エディターで次のクエリを実行します。確認後、ターミナルで Ctrl+C を押して終了します。

```sql
SELECT p.postal_code, sum(d.items) AS items
FROM geo.main.places AS p
JOIN orders.main.totals AS d ON p.town = d.town
GROUP BY p.postal_code ORDER BY p.postal_code;
```

結果は `0012345` の 11 件です。配達数のデータセットはそのままに、`geo` を `1.0.1` に更新します。`fdl preview` を再起動して同じ SQL を実行すると、`0012345` の 4 件と `0012346` の 7 件に分かれます。
