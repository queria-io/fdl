---
title: データセットを結合する
---

町ごとの配達数に、別のデータセットから郵便番号を付けて集計します。[依存関係を固定して更新する](/ja/guides/dependencies)の最後で、町名と郵便番号のデータセット `geo` を `1.0.0` に戻した状態から始めます。

## 町ごとの配達数を用意する

`report/` から一つ上のディレクトリに移り、配達数のデータセット `deliveries` を作ります。配達数は East が 4 件、West が 7 件です。

```sh
cd ..
fdl init deliveries
cd deliveries
printf 'town,items\nEast,4\nWest,7\n' > totals.csv
fdl add totals.csv --table main.totals --type items=integer
fdl build
fdl tag 1.0.0
fdl publish ../releases/deliveries --tag 1.0.0
```

## 郵便番号ごとに集計する

`report/` に戻り、配達数を `orders` という別名で追加します。

```sh
cd ../report
fdl install ../releases/deliveries/versions/1.0.0/datapackage.json --as orders
fdl preview
```

配達数のテーブルには町名と件数しかありません。そこで、両方のテーブルにある町名（`town`）で結合し、`geo` から取得した郵便番号（`postal_code`）ごとに配達数を合計します。この例では、町名ごとに郵便番号が一つ決まります。

表示された URL をブラウザーで開き、SQL エディターで次のクエリを実行します。

```sql
SELECT p.postal_code, SUM(d.items) AS items
FROM geo.main.places AS p
JOIN orders.main.totals AS d ON p.town = d.town
GROUP BY p.postal_code
ORDER BY p.postal_code;
```

`geo` の `1.0.0` では East と West の郵便番号が同じなので、結果は 1 行です。

| postal_code | items |
| --- | ---: |
| `0012345` | 11 |

## 郵便番号だけを更新して再集計する

ターミナルで Ctrl+C を押してプレビューを終了します。`geo` はローカルパスで取得したため、`--from` で訂正版の `datapackage.json` を指定します。`orders` は変更しません。

```sh
fdl update geo --from ../releases/places/versions/1.0.1/datapackage.json
fdl preview
```

同じ SQL をもう一度実行します。`1.0.1` では West の郵便番号が `0012346` に変わったため、結果が 2 行に分かれます。

| postal_code | items |
| --- | ---: |
| `0012345` | 4 |
| `0012346` | 7 |

確認が終わったら、ターミナルで Ctrl+C を押してプレビューを終了します。
