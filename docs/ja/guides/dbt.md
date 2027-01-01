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
  "licenses": ["CC-BY-4.0"]
}
```

新しい作業環境や CI でも、公開先を `fdl host add` で登録し、公開済みなら `fdl ducklake fetch` で作業カタログを取得してから、次の手順を実行します。

```sh
dbt build --profiles-dir .
fdl config dbt target/manifest.json
fdl table add sales.parquet
fdl check
```

`main.sales` の題名が `Sales` で、説明のある列が 2 つあることを確認します。FDL は有効な `table`、`incremental`、`view` モデルの説明を取り込みます。マニフェストのスキーマとエイリアスをテーブル名と照合します。各項目は 1 か所だけに書いてください。dbt のモデルのパスの下に FDL の説明を置く場合は、`.dbtignore` に `*.fdl.yml` を追加します。

環境変数 `FDL_AUTHOR_NAME` か Git の `user.name` に、公開する作者名を設定してください。

```sh
fdl publish
```

変更するたびにビルド、取り込み、検査を繰り返します。[DuckLake のテーブル](/ja/guides/publishing#ducklake-カタログの続きをビルドする)を作るプロジェクトでは `fdl config ducklake metadata.db` を実行し、`fdl table add` を省きます。

FDL は公開したモデルどうしの依存関係を `fdl:dependsOn` に記録します。コンパイルした SQL を含める場合は、先にマニフェストの `compiled_code` を確認します。パスや変数の値が入ることがあります。`fdl config dbt target/manifest.json --sql` を実行すると、次にデータや説明を変えたときに `fdl:sql` として公開します。

## キーを確認して取り込む

マニフェストを作ってから `fdl check` を実行します。`declared` はコミットする一意キーと外部キーです。`candidate` は dbt のノード名と宣言の候補です。JSON の部分を独立した `*.fdl.yml` ファイルに保存できます。`skipped` にはテストや制約を採用できなかった理由が出ます。

列に指定した `unique` と `relationships` のテストから候補を探します。条件付きのテスト、式、標準と異なる失敗条件は除きます。`relationships` だけでは参照先が一意かどうか分かりません。テストから宣言を自動で追加することはありません。増分更新の設定 `unique_key` もキーの宣言には使いません。

モデルと列の制約から `unique` と `foreign_key` を取り込むには、次のコマンドを実行します。SQL も公開する場合は、同じコマンドに `--sql` を付けます。

```sh
fdl config dbt target/manifest.json --import-constraints
```

外部キーには `to` と `to_columns` を使います。FDL はモデルの依存先を調べ、モデル名を直接書いた参照か、コンパイル後の完全なテーブル名と照合します。対応していない式や、参照先が決まらない制約は理由を表示します。両方のテーブルを同じデータセットに含めてください。モデルを変えたらマニフェストを作り直します。

制約の取り込みを有効にしなくても、モデルの `config.meta` に直接宣言できます。例えば、店舗ごとに売上番号を付ける場合、売上モデルに次の設定を書きます。

```yaml
config:
  meta:
    unique_keys:
      - [store_id, sale_number]
    foreign_keys:
      - fields: [store_id]
        reference:
          resource: main.stores
          fields: [id]
```

`main.stores` の `id` は主キーか一意キーとして宣言します。各制約は一度だけ書きます。`fdl check` で列の対応を、`fdl commit` で実際の行を検査します。結果の読み方は[マニフェストの仕様](/ja/spec/layout)を参照してください。
