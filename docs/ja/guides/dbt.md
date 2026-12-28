---
title: dbt のモデルを公開する
description: dbt-duckdb で Parquet ファイルを作り、モデルと列の説明と一緒に公開します。
---

FDL はファイルか DuckLake カタログからデータを読み、dbt のマニフェストから説明を読みます。この例では dbt Core、dbt-duckdb、[FDL CLI](/ja/getting-started#インストール) を使います。

## プロジェクトを作る

空のフォルダから始めます。

```sh
fdl init --name shop
fdl host add
mkdir models
```

`dbt_project.yml` に次の内容を保存します。

```yaml
name: shop
version: '1.0.0'
config-version: 2
profile: shop
```

同じ場所に `profiles.yml` を置きます。

```yaml
shop:
  target: local
  outputs:
    local:
      type: duckdb
      path: shop.duckdb
      schema: main
```

次の内容を `models/sales.sql` に保存します。このモデルはプロジェクトのディレクトリにある `sales.parquet` に行を書き出します。

```sql
{{ config(
    materialized='table',
    post_hook="COPY {{ this }} TO 'sales.parquet' (FORMAT PARQUET)"
) }}
select 1 as id, 1200 as amount
union all
select 2, 800
```

`models/sales.yml` にモデルと列の説明を書きます。

```yaml
version: 2
models:
  - name: sales
    description: One row per sale
    config:
      meta:
        title: Sales
        primary_key: [id]
    columns:
      - name: id
        description: Sale identifier
      - name: amount
        description: Total price including tax
```

## ビルドして公開する

`datapackage.json` に次の項目を追加します。FDL が書いた項目は残します。

```json
{
  "language": "en",
  "licenses": ["CC-BY-4.0"],
  "fdl:dbt": { "manifest": "target/manifest.json" }
}
```

```sh
dbt build --profiles-dir .
fdl add sales.parquet
fdl check
fdl preview
```

`main.sales` の題名が `Sales` で、説明のある列が 2 つあることを確認します。FDL は有効な `table`、`incremental`、`view` モデルの説明を取り込みます。マニフェストのスキーマとエイリアスをテーブル名と照合します。各項目は 1 か所だけに書いてください。dbt のモデルのパスの下に FDL の説明を置く場合は、`.dbtignore` に `*.fdl.yml` を追加します。

環境変数 `FDL_AUTHOR_NAME` か Git の `user.name` に、公開する作者名を設定してください。

```sh
fdl commit
fdl publish
```

変更するたびにビルド、取り込み、検査を繰り返します。[DuckLake のテーブル](/ja/guides/publishing#ducklake-カタログの続きをビルドする)を作るプロジェクトでは `fdl:ducklake` を設定し、`fdl add` を省きます。

FDL は公開したモデルどうしの依存関係を `fdl:dependsOn` に記録します。コンパイルした SQL を含める場合は、先にマニフェストの `compiled_code` を確認します。パスや変数の値が入ることがあります。`fdl:dbt` の中に `"sql": true` を設定すると、次にデータや説明を変えたときに `fdl:sql` として公開します。

## キーと結合を宣言する

`config.meta` に `unique_keys` と `foreign_keys` を書きます。`fdl commit` が実際のデータと照合するので、読む人は結合の結果を信頼できます。

```yaml
models:
  - name: sales
    config:
      meta:
        primary_key: [id]
        foreign_keys:
          - fields: [store_id]
            reference: { resource: main.stores, fields: [store_id] }
```

`reference` に書く列は、参照先のテーブルの主キーか一意キーにします。`fdl preview` は、モデルの `unique` 制約と `foreign_key` 制約、`unique` テストと `relationships` テストにあるキーを、そのままコピーできる形で表示します。制約をそのまま使う場合は、`fdl:dbt` の中に `"import_constraints": true` を設定します。
