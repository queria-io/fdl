---
title: dbt でテーブルを作る
---

FDL は作業用データベースを管理し、指定した dbt モデルの実行結果を Iceberg テーブルに変換します。SQL、マクロ、ソース、テストは引き続き dbt で管理します。dbt が必要なのはビルド時だけです。

## 既存のモデルをビルドする

`dbt_project.yml` があるディレクトリで次のコマンドを実行します。`datapackage.json` があれば省略します。

```sh
fdl init
```

dbt Core、dbt-duckdb、プロジェクトの依存ライブラリをインストールした Python 環境を有効にします。マクロやフックも実行されるため、信頼できるプロジェクトを使ってください。

ここでは既存の `stg_places` が [CSV からテーブルを作る](/ja/guides/csv) と同じ町名のデータを返すとします。次のモデルを `models/town_counts.sql` に保存します。

```sql
{{ config(materialized='table') }}

select postal_code, count(*) as towns
from {{ ref('stg_places') }}
group by postal_code
```

dbt だけでテーブルを作る場合は、開発用の `resources` を空にし、モデルは dbt で定義します。ビルド後の `resources` には選択したテーブルが入ります。FDL は dbt の `ref` を配布用の依存先に自動で追加しません。

```sh
fdl build --dbt --select +town_counts --table main.town_counts
fdl preview
```

`+town_counts` の先頭の `+` は上流モデルもビルド対象に含めます。配布するのは `main.town_counts` だけです。この例ではスキーマ名に `main`、テーブル名にモデル名を使います。dbt で別名やカスタムスキーマを指定した場合は、生成後のテーブル名を `--table` に渡してください。

表示された URL を開き、SQL エディターで次のクエリを実行します。

```sql
SELECT towns FROM main.town_counts WHERE postal_code = '0012345'
```

結果は `2` です。ターミナルで Ctrl+C を押してプレビューを終了します。

初回は必要なテーブルをすべて指定します。次回からは、指定しなかったテーブルに前回成功時の結果を使います。指定したモデルが失敗しても、過去の結果で代用しません。

## 更新と検証

`fdl build` は `fdl run` でモデルを実行し、`fdl test` で検証してから `fdl commit` で結果を保存します。

- FDL は dbt-duckdb の出力先にローカルの DuckLake を指定します。dbt-duckdb が作業用カタログを直接開くため、カタログサーバーは不要です。外部ソースの認証情報はプロジェクトの環境に置きます。
- 行の更新方法は dbt の incremental モデルとキーで定義します。モデルの実行範囲を選択しても、入力の変更行までは特定できません。選択した差分モデルを作り直すには `--full-refresh` を付けます。
- FDL は今回の実行で生成したマニフェストと実行結果から名前、依存関係、[説明](/ja/guides/metadata) を取得し、出力テーブルの実際の列型を確認します。配布対象のビューはビルド時に実体化します。ephemeral モデルは入力に使えますが、単独で配布するテーブルは持ちません。
- 必要なモデルやテストが失敗すると、FDL はエラーで終了し、前回のビルド結果を保持します。入力を修正して再実行し、結果を確認してから [配布](/ja/guides/share) します。

## dbt の書き込み先

FDL が手元の DuckLake から配布用の Iceberg テーブルを作るため、ローカルのビルドやテストに Iceberg REST カタログへの接続は不要です。

[dbt v2 では DuckDB から Iceberg に直接書き込む方法](https://docs.getdbt.com/docs/build/iceberg/adapters/duckdb-iceberg-support) もあり、`table` と `incremental` に対応しています。この方法では書き込み先のカタログを設定します。REST カタログ上のテーブルは FDL のリリースとは独立に更新されるため、リリースを再現する場合は [datapackage.json](/ja/spec/) が固定したメタデータを参照します。
