---
title: dbt で表を作る
---

既存の dbt プロジェクトから配布用の表を作れます。SQL、マクロ、ソース、テストは dbt で管理します。FDL は作業用データベースを管理し、指定したモデルの結果を Iceberg の表にまとめます。dbt の実行環境が必要なのは、dbt モデルをビルドする作成者だけです。

## 既存のモデルをビルドする

初めて FDL を使う場合は、`dbt_project.yml` があるディレクトリで次のコマンドを実行します。すでに `datapackage.json` があれば、この手順は省略します。

```sh
fdl init
```

dbt Core、dbt-duckdb、プロジェクトの依存ライブラリをインストールした Python 環境を有効にします。マクロやフックも実行されるため、信頼できるプロジェクトを使ってください。

ここでは既存の `stg_places` が [CSV から表を作る](/ja/guides/csv) と同じ町名のデータを返すとします。次のモデルを `models/town_counts.sql` に保存します。

```sql
{{ config(materialized='table') }}

select postal_code, count(*) as towns
from {{ ref('stg_places') }}
group by postal_code
```

dbt だけで表を作る場合は、開発用の `resources` を空にして、モデル定義を dbt で管理します。選択した出力表が配布用の `resources` に入ります。dbt の `ref` が FDL の配布用の依存先に自動で追加されることはありません。

```sh
fdl build --dbt --select +town_counts --table main.town_counts
fdl preview
```

表示された URL をブラウザーで開き、SQL エディターで次のクエリを実行します。

```sql
SELECT towns FROM main.town_counts WHERE postal_code = '0012345'
```

結果は `2` です。ターミナルで Ctrl+C を押してプレビューを終了します。先頭の `+` で上流モデルもビルドします。配布する表は `main.town_counts` だけです。この例ではスキーマ名を `main`、表名をモデル名としています。dbt で別名やカスタムスキーマを指定している場合は、生成後の表名を `--table` に渡します。

データセットの一部を更新する場合、選択していない表には前回成功した結果を使います。初回は必要な出力をすべて含めてください。選択したモデルが失敗したときは、過去の結果で代用しません。

## 更新と検証

- FDL は dbt-duckdb にローカルの DuckLake を出力先として渡します。外部ソースの認証情報はプロジェクトの環境に置きます。dbt-duckdb が作業用カタログを直接開くため、ビルド中も一時的なカタログサーバーを起動しません。
- 行の更新方法は dbt の incremental モデルとキーで定義します。モデルの実行範囲を選択しても、入力の変更行までは特定できません。選択した差分モデルを作り直すには `--full-refresh` を付けます。
- FDL は今回の実行で生成したマニフェストと実行結果から名前、依存関係、[説明](/ja/guides/metadata) を取得し、出力表の実際の列型を確認します。配布対象のビューはビルド時に実体化します。ephemeral モデルは入力に使えますが、単独で配布する表は持ちません。
- 必要なモデルやテストが失敗すると、FDL はエラーで終了し、前回のビルド結果を保持します。入力を修正して再実行し、結果を確認してから [配布](/ja/guides/share) します。

## dbt の書き込み先

この手順では dbt Core と dbt-duckdb を使い、手元の DuckLake に書き込みます。FDL が選択した出力を Iceberg の表として配布するため、ローカルのビルドやテストに Iceberg REST カタログへの接続は不要です。

[dbt v2 では DuckDB から Iceberg に直接書き込む方法](https://docs.getdbt.com/docs/build/iceberg/adapters/duckdb-iceberg-support) もあり、`table` と `incremental` に対応しています。この方法では書き込み先のカタログを設定します。REST カタログ上の表は FDL のリリースとは独立に更新されるため、リリースを再現する場合は [datapackage.json](/ja/spec/) が固定したメタデータを参照します。
