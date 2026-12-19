---
title: ❄️ FDL — Frozen Data Lake
sidebar:
  label: Overview
---

FDL は[データセット](/ja/concepts/datasets)のパッケージマネージャーです。

分析のために整えたテーブルを、読み取り専用のデータベースとして共有できます。受け取った人は同じ前処理を繰り返さずに、自分の分析やアプリに使えます。

- 別々に配布されたデータセットを、手元の SQL で結合できます。
- データに付属する全文検索インデックスを、複数のアプリで再利用できます。
- バージョンを固定すれば、データの更新後も当時の集計を再現できます。

![作る人がデータを整えてデータセットとして共有し、使う人はそのまま分析やアプリ開発に使えます。](/overview-ja.svg)

## データセットを使う

コーヒーショップの売上を調べてみましょう。[FDL をインストール](/ja/installation)したら、プロジェクトのディレクトリで次のコマンドを実行します。

```sh
fdl install example/coffee_shop
fdl duckdb --ui
```

[queria.io](/ja/integrations/queria) から `coffee_shop` を取得し、顧客、商品、注文、売上の 4 つのテーブルに接続した状態で [DuckDB UI](/ja/integrations/duckdb) が開きます。商品ごとの売上は、次の SQL で確認できます。

```sql
SELECT product, revenue FROM coffee_shop.main.sales ORDER BY revenue DESC;
```

[Getting Started](/ja/getting-started) では、別のデータセットから原価を取得し、売上と組み合わせて商品ごとの粗利益を計算します。

## 同じデータで分析を再現する

FDL は、プロジェクトで使うデータのバージョンと取得先を [datapackage.lock](/ja/guides/dependencies) に記録します。売上の訂正版が出ても、更新するまでは元のデータを使い続けられます。

訂正が粗利益にどう影響したかを調べるには、[新旧のバージョンを別名で追加](/ja/guides/install#同じデータセットのバージョンを比較する)して、同じ計算を試せます。

## 自分のデータを共有する

計算した粗利益も、元データの利用条件が許せば、新しいデータセットとして共有できます。結果を CSV に保存して[テーブルを作り](/ja/guides/csv)、[列の説明](/ja/guides/metadata)に計算方法や通貨を書いておけば、受け取った人は売上と原価を結合し直さずに済みます。

- [自分のサイトで配布する](/ja/guides/site)と、閲覧者は FDL をインストールせずにブラウザーで集計できます。
- [queria.io に公開する](/ja/guides/registry)と、利用者はカタログでデータセットを探し、名前を指定して取得できます。

どちらも [SQL は利用者の端末で実行される](/ja/concepts/standards)ため、集計用のサーバーを運用する必要はありません。
