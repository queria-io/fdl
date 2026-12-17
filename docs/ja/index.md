---
title: FDL · Frozen Data Lake
---

FDL（Frozen Data Lake）は、CSV や SQL モデルから静的データベースを作って配布するツールです。データと閲覧画面を静的サイトに置けば、URL を開いた人がブラウザーで SQL を実行できます。

[サンプルで最初のデータベースを作る](/ja/getting-started)

## 集計結果を見た人が、別の質問をしたくなったら

コーヒーショップの売上ランキングを公開したところ、「販売数で並べると、どの商品が一番ですか？」と聞かれました。

グラフを追加すれば、この質問には答えられます。元の CSV を渡せば、相手が自分で分析できますが、注文と商品をどう結合するか、どの時点のデータを使ったかも伝える必要があります。

## 静的データベースとは

[静的データベース（Static Database）](/ja/concepts/static-database)では、公開者がオープンな形式のファイルをオブジェクトストレージから配信し、利用者のアプリに組み込まれたクエリエンジンが検索や集計を行います。

売上金額と販売数を含む表を一度公開すれば、利用者は自分のブラウザーでランキングの基準を変えられます。公開者が SQL を処理するサーバーを運用する必要はありません。

## FDL で売上の表を共有する

作成者は、注文と商品を結合する SQL を一度書きます。`fdl build` は集計結果を `main.sales` という表にし、元の表や列の説明と一緒に、バージョンを付けたデータセットにまとめます。

`fdl export --site` で閲覧画面とデータセットを一緒に出力できます。公開したページを開いた人は、SQL エディターで販売数の多い順に並べられます。

```sql
SELECT product, units, revenue
FROM main.sales
ORDER BY units DESC
```

[サンプル](/ja/getting-started)では、売上は Latte が 15 ドルで首位ですが、販売数は Espresso が 4 杯で首位です。

同じデータセットを[別のプロジェクトにインストール](/ja/guides/dependencies)して、手元の表と結合することもできます。新しい売上データが公開された後も、元のバージョンを指定すれば同じ集計を再現できます。

## 目的から探す

- [サンプルデータで静的サイトを作る](/ja/getting-started) · [dbt で表を作る](/ja/guides/dbt)
- [表と列に説明を付ける](/ja/guides/metadata) · [リリースを配布する](/ja/guides/share)
- [データセットをインストール・更新する](/ja/guides/dependencies) · [データセットを結合する](/ja/guides/join)
- [ビルドとリリースの仕組みを知る](/ja/concepts/storage)
- [DuckDB からデータセットを直接開く](/ja/integrations/duckdb)
