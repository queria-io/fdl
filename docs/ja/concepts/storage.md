---
title: ビルドとリリースの仕組み
---

[`fdl build`](/ja/reference/cli#fdl-build) はデータセットを作成・検証し、ローカルにコミットを保存します。その後の操作は、誰と何を共有するかで選びます。

| 共有先 | コマンド | 共有するもの |
| --- | --- | --- |
| 開発用リポジトリ（Repository） | `fdl push` | 現在のコミットとそこからたどれる開発履歴 |
| 配布先（Distribution） | [`fdl publish`](/ja/guides/share) | タグで選んだリリースと、その利用に必要なファイル |

## ローカルから直接配布する

手元でビルドしたデータセットを、リモートリポジトリを経由せずに配布できます。

```sh
fdl build
fdl preview
```

確認後に Ctrl+C でプレビューを終了し、現在のコミットに名前を付けて配布します。

```sh
fdl tag 1.0.0
fdl publish ../releases/coffee_shop --tag 1.0.0
```

`fdl tag` はコミットに名前を付けます。`fdl publish` は [リリース](/ja/concepts/versioning)を `../releases/coffee_shop/versions/1.0.0/` に書き出し、`datapackage.json` の `version` にタグ名を記録します。閲覧できる人は配布先の権限で決まります。

最後に `latest` が `versions/1.0.0/datapackage.json` を指すように更新します。過去のリリースを追加するときは `--no-latest` で現在の参照を維持できます。[レジストリへの登録](/ja/guides/registry)は別の操作です。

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

## データファイルを再利用できる条件

開発履歴とリリースは同じストレージに置けます。開発履歴は非公開とし、利用者には配布対象のファイルだけを読めるようにします。

`fdl publish` が Parquet ファイルを再利用するには、形式に互換性があり、ファイルが変更されず、含まれる行と列をすべて配布できる必要があります。例えば削除した行がファイルに残っている場合は、配布できるデータだけを別に書き出します。

[共有ファイル](/ja/spec/storage)は、保存中のコミットやリリースが一つでも参照している間は削除できません。保持やアクセス制御を保証できない場合は、配布用に独立したコピーを作ります。

## データセットのバージョンを固定する

Iceberg はテーブルごとにスナップショットを管理します。FDL は複数のテーブルと説明、[統計](/ja/reference/profiles)を一つのリリースにまとめます。インストール時に選んだリリースを [datapackage.lock](/ja/spec/lock) に記録し、[依存先を更新](/ja/guides/dependencies)するまで同じバージョンを使います。

リモートにデータを置く方法は [保存先と読み取り](/ja/reference/storage)、目録の各項目は [データセットの配布形式](/ja/spec/) を参照してください。
