---
title: SQL と dbt で表を作る
description: 作業用の DuckLake または外部カタログで表を作り、公開します。
---

[ファイルを取り込む](/ja/creating/import)と、FDL が作業用に DuckLake カタログを用意します。ファイルの置き場所は自動で決まります。ここでは、SQL で別の表を作る方法と、既存の dbt プロジェクトや外部のカタログを使う方法を紹介します。

## SQL で表を作る

`main.sales` を取り込んだプロジェクトで次を実行します。

```sh
echo 'CREATE TABLE main.totals AS SELECT code, sum(amount) AS total FROM main.sales GROUP BY code' | fdl sql -
echo 'SELECT * FROM main.totals ORDER BY code' | fdl sql -
fdl check
```

次にプロジェクトを開いたときも `main.totals` が残ります。作業中のカタログにある表はすべて公開の対象です。集計結果だけを公開したい場合は、別のプロジェクトに[依存先を追加](/ja/using/install)し、その表を入力にします。

## 作業用のカタログで dbt を実行する

dbt プロジェクトのルートで `fdl init` を実行し、`dbt-duckdb` と `fdl-cli` を同じ Python 環境に入れます。例では `code` と `amount` 列を持つ `main.sales` を、依存名 `shop` で集計します。

[認証付きの依存先](/ja/publishing/authentication)の場合は URL を確認し、`FDL_DEP_SHOP_TOKEN` または URL に対応する `credentials.toml` を用意します。インストール時とビルド時の両方で読み取り権限が必要です。認証情報を `profiles.yml` やモデルに書く必要はありません。信頼できるプロジェクトだけで実行してください。

```sh
fdl install https://data.example.org/shop/ --name shop
fdl install --frozen
```

プロジェクト直下に次の `fdl_inputs.py` を置きます。公開・非公開のどちらにも同じ設定を使えます。プラグインは接続時に固定した入力を検証し、非公開の表は必要な範囲を取得します。`fdl mirror` は不要です。直接の認証にはこの機能を含むビルドが必要です。0.56.1 以前は公開入力だけに対応します。

```python
from dbt.adapters.duckdb.plugins import BasePlugin
import fdl


class Plugin(BasePlugin):
    def configure_connection(self, conn):
        fdl.attach_inputs(conn)
```

`profiles.yml` の出力設定に次の項目を入れます。書き込み先は dbt が開き、接続ごとにプラグインを呼びます。

```yaml
type: duckdb
path: ":memory:"
database: work
schema: main
extensions: [httpfs, iceberg, ducklake]
attach:
  - path: "ducklake:{{ env_var('FDL_WORKING', '') }}"
    alias: work
    is_ducklake: true
    options:
      data_path: "{{ env_var('FDL_DATA_PATH', '') }}"
      data_inlining_row_limit: 0
module_paths: ["."]
plugins:
  - module: fdl_inputs
```

次のモデルを `models/totals.sql` に保存します。

```sql
{{ config(materialized='table') }}
SELECT code, sum(amount) AS total
FROM shop.main.sales
GROUP BY code
```

```sh
fdl run -- dbt build
fdl check
fdl status
```

`fdl run` は手元のロックを確認し、dbt に[環境変数](/ja/reference/cli)を渡します。dbt は `FDL_WORKING` と `FDL_DATA_PATH` を使って `fdl sql` と同じ場所に表を書き込みます。作業用の中間表は公開対象のカタログから外してください。dbt の説明を活用する場合は、ビルド時に `target/manifest.json` から[表の説明](/ja/creating/metadata)を生成します。配布したい SQL は[名前付きファイル](/ja/creating/resources)に指定します。

## 既存の DuckLake カタログを使う

すでに dbt の出力先が `metadata.db`、データの保存先が `tables/` の場合は、`dbt build` の後、`fdl check` の前に `fdl config ducklake metadata.db --path tables/` を実行します。設定は手元に保存されます。コミットの前に書き込み側の接続を閉じます。

### オブジェクトストレージに直接書き込む

この例には別のデータセットを使います。新しい空のフォルダから始めます。バケット、プレフィックス、URL を自分のものに置き換えます。

```sh
fdl init --name orders
fdl host add s3://example-bucket/samples/orders/ --url https://data.example.org/samples/orders/ --name remote
```

既存の [DuckLake](https://ducklake.select/) データセットを使う場合は、外部カタログと、公開先のルートから見たデータの保存場所を指定します。

```sh
fdl config ducklake metadata.db --path tables/
```

`fdl commit` はカタログの最新のスナップショットを読み、DuckLake のテーブルごとに `<schema>.<table>` という名前のテーブルを作ります。データファイルは DuckLake が書いた場所のまま参照するので、公開先かデータセットのディレクトリに、すでにある必要があります。

- `DATA_INLINING_ROW_LIMIT 0` で書いてください。行や削除をカタログの中に持つテーブルは拒否します
- 64 ビットより広い整数と `UBIGINT` には、対応する Iceberg の型がありません。`BIGINT` か `DECIMAL` にキャストしてください
- 既定値を付けて列を追加したテーブルは拒否します。その列を含めてテーブルを作り直してください
- パーティションのあるテーブルは、パーティションの無い Iceberg テーブルとして書きます

バケット用の S3 シークレットを設定した DuckDB で次の SQL を実行します。DuckDB がデータファイルを公開先に書き込みます。コミットする前に DuckDB を終了します。

```sql
ATTACH 'ducklake:metadata.db' AS lake
  (DATA_PATH 's3://example-bucket/samples/orders/tables/', DATA_INLINING_ROW_LIMIT 0);
CREATE TABLE lake.main.orders AS SELECT 1 AS id;
```

```sh
fdl publish --to remote
```

### 公開済みのバージョンの続きをビルドする

一部の行だけを追加または置き換えるビルドには、前のビルドが残した DuckLake カタログが必要です。各コミットはカタログのコピーを公開先に保存できます。コピーは、ビューとマクロの SQL を含め、データと同じ範囲に公開されます。

新しい作業環境や CI では、カタログの取得前に公開先と外部カタログを設定し直します。この例では `datapackage.json` と `README.md` を別の空のフォルダにコピーし、そこで次のコマンドを実行します。

```sh
fdl host add s3://example-bucket/samples/orders/ --url https://data.example.org/samples/orders/ --name remote
fdl config ducklake metadata.db --path tables/
fdl ducklake fetch --to remote
```

`fdl ducklake fetch` は、指定が無ければ最新のバージョンを取得します。すでにあるカタログは上書きしません。まだ何も公開されていない場合は、そのことを表示して成功します。

データファイルは公開先に残り、ビルドは新しいファイルを公開先に直接書けます。DuckDB は自身の認証情報でファイルを読み書きします。DuckDB で S3 シークレットをもう一度設定します。公開先のデータパスの URL を指定して、取得したカタログを ATTACH し、行を追加します。

```sql
ATTACH 'ducklake:metadata.db' AS lake
  (DATA_PATH 's3://example-bucket/samples/orders/tables/', OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0);
INSERT INTO lake.main.orders VALUES (2);
```

DuckDB を終了し、更新を公開します。

```sh
fdl publish --to remote
```

### コミット中にリモートファイルを再利用する

S3 にある DuckLake の初回コミットでは、データファイルと削除ファイルをすべて保存できる、本人だけが読める既存のディレクトリを `FDL_SCAN_TEMP_DIR` に指定できます。FDL は SHA-256 の計算中にファイルを一時保存し、キー検査とプロファイル生成で再利用します。正常終了時とエラー時に一時ファイルを削除します。強制終了時には残ることがあります。

未指定の場合、ローカルファイルやハッシュが既知のファイルが混在する場合、事前確認で空き容量が足りない場合は、元の保存先から読み取ります。DuckDB などが使う分の空き容量も確保してください。

### キー検査とプロファイル生成のメモリを調整する

`FDL_SCAN_MEMORY_MIB=4096` を指定すると、読み取り接続ごとに DuckDB のメモリを 4096 MiB、スレッド数を最大 4 に設定します。値には 128 以上の整数を MiB 単位で指定します。未指定時は DuckDB の既定値を使います。小さい値を指定すると検査に時間がかかり、一時ディスクを使う場合があります。制限の対象は DuckDB のバッファで、プロセス全体の使用量は上限を超える場合があります。キーの検査は全件を対象にします。

## 読み取り専用の DuckLake カタログを公開する

Iceberg の表に加えて VIEW やマクロも配布するときに使います。公開前にすべての定義と既定値を確認してください。DB を読める人には SQL 本文や定数も見えます。認証情報や非公開のパスは書かないでください。信頼できる DB と SQL だけを利用し、作成者用の `commits/` は非公開にしてください。

```sh
fdl publish --ducklake -m "売上表と SQL 定義を公開"
```

公開する版ごとに、最初のアップロードで指定します。先にアップロードするときは `fdl push --ducklake` を実行します。アップロード済みのコミットには追加できません。説明だけをコミットすると前の定義を引き継ぎます。通常のコミットでは行が変わらなくても VIEW とマクロの変更を記録します。

新しく公開する DB は DuckLake 1.0 形式です。読み取りには DuckDB 1.5.2 以上を使ってください。1.5.0 と 1.5.1 の既定の拡張機能は DuckLake 0.4 を要求します。公開側の FDL CLI には引き続き DuckDB 2.0.1 以上が必要です。入れ子のスキーマは公開できません。VIEW とマクロで使う SQL も読み手の DuckDB で使える必要があります。

FDL 0.60.0 でアップロードした DB は変更されません。中断した公開を同じ形式で完了するには元の CLI で再試行します。DuckDB 1.5 系から読めるようにするには、新しいコミットの初回アップロードで `--ducklake` を指定します。

`fdl url` で版を一度解決し、COMMIT をそのコミット ID に置き換えます。クエリの途中で公開先を変えないでください。

```sql
ATTACH 'ducklake:https://example.org/shop/catalog/COMMIT/metadata.db'
  AS shop (READ_ONLY);
USE shop;
SELECT * FROM main.sales;
```

テーブルマクロ内の表名は呼び出し側のカタログで解決されることがあります。版ごとに専用の接続を使うか、DuckDB の `query_table` に完全修飾した表名を渡してください。次の定義は公開前に作業用カタログに作ります。

```sql
CREATE MACRO main.rows_of(tab) AS TABLE FROM query_table(tab);
```

2 つの版を `older` と `newer` として接続したら、それぞれの表を指定します。

```sql
SELECT count(*) FROM older.main.rows_of('older.main.sales');
SELECT count(*) FROM newer.main.rows_of('newer.main.sales');
```

両形式で同じデータ Parquet を使います。DuckLake には削除用ファイルも必要です。削除した行はクエリから消えても元ファイルには残るため、行ごとの閲覧制限が必要な場合はファイルの直接取得を許可しないでください。
