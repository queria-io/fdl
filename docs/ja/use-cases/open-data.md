---
title: オープンデータの公開
---

自治体が毎月、公共図書館の一覧を公開します。住民は[カタログ](/ja/concepts/catalogs)で図書館を探せます。研究者は同じリリースをインストールし、地区別の館数を集計できます。

## 毎月の一覧を公開する

1. [CSV を取り込み](/ja/guides/csv)、テーブルに `main.libraries` と名前を付けます。図書館コードは先頭のゼロを残すため文字列にします。
2. [列に説明を付けます](/ja/guides/metadata)。分館の数え方、調査日、出典、再利用のライセンスを明記します。
3. `@city/libraries` として[レジストリに公開](/ja/guides/registry)し、カタログのリンクを案内します。

## 公開したデータを確認する

利用者と同じ権限で閲覧画面を開き、地区ごとの館数を元の資料と照合します。次の例では 1 館につき 1 行とします。

```sql
SELECT district, count(*) AS branches
FROM main.libraries
GROUP BY district
ORDER BY district
```

訂正時は新しいバージョンを公開します。過去のレポートを再現できるように、元のファイルも残します。

## 市のデータを一か所で案内する

人口統計は別のプロジェクトで管理し、同じレジストリに `@city/population` として公開します。[市のカタログ](/ja/concepts/catalogs)には図書館一覧と人口統計の両方が自動で掲載されます。
