---
title: ビルドとリリースの仕組み
---

[`fdl build`](/ja/reference/cli#fdl-build) はデータセットを作り、検証後にコミットとして保存します。[`fdl push`](/ja/guides/share) は保存済みのコミットを指定先に転送します。

```sh
fdl build
fdl preview
```

確認後に Ctrl+C でプレビューを終了し、現在のコミットに名前を付けて配布します。

```sh
fdl tag 1.0.0
fdl push ../releases/coffee_shop
```

`fdl tag` はコミットに名前を付けるだけです。`push` が `../releases/coffee_shop/1.0.0/` に書き出す [リリース](/ja/concepts/versioning)には、タグ名が `version` として入ります。公開範囲は保存先の権限で決まります。

## ビルドの流れ

1. [`fdl run`](/ja/reference/cli#fdl-run) が入力を取り込み、SQL や dbt モデルを実行します。
2. [`fdl test`](/ja/reference/cli#fdl-test) がテーブルの構造とデータを検証します。
3. [`fdl commit`](/ja/reference/cli#fdl-commit) が説明を統合し、Iceberg メタデータ、統計、設定済みの索引をそろえて保存します。

各工程は個別にも実行できます。ローカルでは、最後に成功したコミットの内容を `dist/` で確認できます。途中で失敗しても、保存済みのコミットは変わりません。

## テーブルの作成と更新

`fdl build` は DuckDB で SQL を実行し、[DuckLake](https://ducklake.select/docs/stable/specification/introduction) の作業用カタログにテーブルの構造とファイルの一覧を記録します。カタログサーバーを起動せずに、行の更新や [dbt モデルの実行とテスト](/ja/guides/dbt) ができます。

FDL は作業用カタログをローカルの DuckDB ファイルに保存します。同じカタログを更新できるのは一度に 1 プロセスです。1 回の dbt 実行では複数のモデルを並列に処理できます。

ビルド中も `fdl preview` は保存済みのコミットを開きます。転送中に新しいコミットができても、`fdl push` の対象は変わりません。

FDL は、ある時点のデータベースの状態を記録した DuckLake のスナップショットから、配布するテーブルをまとめて取り出します。例えば、注文の明細と売上の集計に同じ時点のデータを使えます。

## データセットの配布

FDL は各テーブルを Apache Iceberg 形式でデータセットにまとめます。配布用の `datapackage.json` に、各テーブルの Iceberg メタデータの場所を記録します。読み取りツールはこのメタデータから、読み込む Parquet ファイルと除外する削除済みの行を特定します。作成者の DuckLake カタログは不要です。

ビルド時にデータをリモートに保存した場合、`push` は転送先で内容が一致するファイルを再利用します。データがすべて揃っていれば、転送するのはメタデータだけです。SQL や統計の計算はやり直しません。

互換性があり、内容が変わらない Parquet ファイルは共有できます。行や列を正しく再現できない場合は、FDL が該当するデータを書き出します。過去のリリースが参照するファイルも、そのリリースと一緒に残します。

## データセットのバージョンを固定する

Iceberg はテーブルごとにスナップショットを管理します。FDL は複数のテーブルと説明、[統計](/ja/reference/profiles)を一つのリリースにまとめます。インストール時に選んだリリースを [datapackage.lock](/ja/spec/lock) に記録し、[依存先を更新](/ja/guides/dependencies)するまで同じバージョンを使います。

リモートにデータを置く方法は [保存先と読み取り](/ja/reference/storage)、目録の各項目は [データセットの配布形式](/ja/spec/) を参照してください。
