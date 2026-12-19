---
title: 依存関係を固定して更新する
description: 同じデータセットを別名で使い分け、更新するバージョンを選びます。
---

`fdl install` で取得したデータセットを依存先と呼びます。FDL は使うバージョンと参照先を [datapackage.lock](/ja/spec/lock) に記録します。公開者が新版を出しても、手元の分析には引き続き同じ版を使えます。

## 一括更新と個別更新

月次レポートと日々の分析で、同じ売上データを使う例です。空のディレクトリで、レポート用の `monthly` は `1.0.0` に固定し、分析用の `daily` はバージョンを省略して取得します。

```sh
fdl install example/coffee_shop@1.0.0 --as monthly
fdl install example/coffee_shop --as daily
fdl install example/coffee_costs
```

更新するかどうかは別名ごとに決まります。バージョンを省略してレジストリから取得したものだけが、通常の更新対象です。

| コマンド | 更新対象 |
| --- | --- |
| `fdl update` | `daily` と `coffee_costs` |
| `fdl update daily` | `daily` のみ |
| `fdl update monthly` | なし。固定した版はスキップします。 |

更新先は、取得元のレジストリで公開者が指定した既定の版です。例えば、`coffee_shop` の既定の版が `1.0.1` に変わった後で `fdl update daily` を実行すると、`daily` は `1.0.1`、`monthly` は `1.0.0` になります。

一括更新で 1 件でも検証に失敗すると、ほかの依存先も含めて `datapackage.lock` は変わりません。

## 固定したバージョンを変更する

月次レポートに訂正版を使うには、`--from` で更新先を指定します。SQL ではこれまでどおり `monthly.main.sales` を使えます。

```sh
fdl update monthly --from example/coffee_shop@1.0.1
```

これで `monthly` は `1.0.1` に固定されます。固定を解除したい場合は、バージョンを省略します。実行時に既定の版に切り替わり、次回から `fdl update` の対象になります。

```sh
fdl update monthly --from example/coffee_shop
```

## URL やローカルパスで取得した版を切り替える

HTTPS URL やローカルパスを指定した場合も、取得した版は固定されます。切り替えるときは、別のリリースの `datapackage.json` を `--from` で指定します。

ここからは、郵便番号を訂正した前後で SQL の結果を比べます。[リリースを配布する](/ja/guides/share)で作った `releases/` と同じ階層で始めます。`places/` にいる場合は `cd ..` で一つ上に移動してください。

### 1.0.0 のデータを確認する

```sh
mkdir report
cd report
fdl install ../releases/places/versions/1.0.0/datapackage.json --as geo
fdl preview
```

表示された URL を開き、SQL エディターで次のクエリを実行します。

```sql
SELECT town FROM geo.main.places WHERE postal_code = '0012345' ORDER BY town;
```

結果は `East` と `West` です。ターミナルで Ctrl+C を押してプレビューを終了します。

### 訂正版を用意する（公開者）

すでに `1.0.1` を受け取っている場合は、`../releases/places/versions/1.0.1/` に置いて次に進みます。

自分で訂正する場合は、`../places/data/places.csv` の `0012345,West` を `0012346,West` に変更し、`report/` から次のコマンドを実行します。

```sh
cd ../places
fdl build
fdl tag 1.0.1
fdl publish ../releases/places --tag 1.0.1
cd ../report
```

### 訂正を取り込む（利用者）

`1.0.1` を配布しただけでは、`report/` の `geo` は `1.0.0` のままです。次のコマンドで参照先を切り替えます。

```sh
fdl update geo --from ../releases/places/versions/1.0.1/datapackage.json
fdl preview
```

同じ SQL を実行すると、今度は `East` だけが返ります。Ctrl+C で終了し、`datapackage.lock` の変更を確認します。

分析に使った SQL と一緒に `datapackage.lock` を保存します。検証済みのファイルを置く `.fdl/` はバージョン管理から外します。別の環境でも同じ版を使えるよう、配布元のリリースも残してください。

### 以前の版に戻す

```sh
fdl update geo --from ../releases/places/versions/1.0.0/datapackage.json
```

次のガイド「[データセットを結合する](/ja/guides/join)」では、このまま `report/` で作業を続けます。
