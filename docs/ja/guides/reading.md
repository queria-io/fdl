---
title: 読む
description: 公開されたデータセットの最新のバージョンか固定したバージョンを DuckDB で読み、テーブルと説明を確認します。
---

公開されたデータセットは HTTP で読みます。このページでは、公開先の読み取り用 URL（`https://data.example.org/shop` など）を `<url>` と書きます。末尾のスラッシュを除いた URL に置き換えてください。[はじめての公開](/ja/getting-started)の `shop` を使う場合は、`shop` で `fdl serve` を実行し、別のターミナルで `<url>` に `http://localhost:8000` を指定します。

## データセットを ATTACH する

`fdl url --sql` は、データセットを DuckDB に ATTACH する文を出力します。バージョンを一覧にし、最新のバージョンと `1.1.0` を読む SQL をそれぞれ表示します。ほかのデータセットでは、一覧からバージョンを選び、そのスキーマ名とテーブル名をクエリに使います。

```sh
fdl log --from <url>
fdl url --sql --from <url>
fdl url --sql --from <url> 1.1.0
```

出力された文は、公開先の Iceberg REST カタログに接続します。`fdl` がなくても、DuckDB で直接この文を書けます。最新のバージョンには `/rest`、特定のバージョンには `/rest/<commit>` を使います。`<commit>` は `fdl log` または[バージョンの一覧](#バージョンを確認する)で確認したコミット ID に置き換えます。

DuckDB を起動し、同じセッションで 2 つのカタログに別々の名前を付けて接続します。`shop` の最新のバージョンが `1.1.1` で、固定したバージョンが `1.1.0` の場合、1 つ目のクエリは 4 行、2 つ目は 3 行を返します。DuckDB 2 では `endpoint` が非推奨だという警告が出ます。

```sql
INSTALL iceberg; LOAD iceberg;

ATTACH 'shop' AS shop (TYPE iceberg, ENDPOINT '<url>/rest',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
ATTACH 'shop_pinned' AS shop_pinned (TYPE iceberg, ENDPOINT '<url>/rest/<commit>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');

SELECT * FROM shop.main.sales;
SELECT * FROM shop_pinned.main.sales;
```

- `/rest` は、`ATTACH` した時点の最新のバージョンを指します。リーダーはその応答を 60 秒キャッシュすることがあります。新しいバージョンを読むには、もう一度 ATTACH します
- DuckDB 2.0 より前では、スキーマ `main` のテーブルを見つけるために `DEFAULT_SCHEMA 'main'` が必要です。`fdl url --sql` は、`main` にテーブルのあるバージョンならこれを追加します。`main` スキーマの無いデータセットでは追加しないでください。DuckDB 2.0 は、既定のスキーマが存在しないと ATTACH を拒否します

## バージョンを確認する

`fdl log --from <url>` は、バージョンをコミット ID と一緒に一覧にします。同じ内容は `<url>/datapackage.json` の `fdl:version` と `fdl:commit` にもあります。

```sql
SELECT r."fdl:version" AS version, r."fdl:commit" AS commit
FROM (SELECT unnest(resources) AS r FROM read_json('<url>/datapackage.json'));
```

最新のバージョンは、番号が最も大きいものです。

## カタログを使わずに 1 つのテーブルを読む

コミットの各テーブルは、決まったパス `catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json` に Iceberg メタデータを持ちます。

```sql
SELECT * FROM iceberg_scan('<url>/catalog/<commit>/main.sales/metadata/v1.metadata.json');
```

## 説明を読む

コミットの目録は、データセット・スキーマ・テーブル・列の題名と説明を、翻訳と一緒に持ちます。SQL で読めます。

```sql
SELECT r.name, r.title
FROM (SELECT unnest(resources) AS r FROM read_json('<url>/commits/<commit>.json'))
WHERE r."fdl:files" IS NOT NULL;
```

コミットのどのテーブルにも題名が無い場合は、`title` の列が無いため、このクエリは失敗します。

`fdl push` は、テーブルと列の題名と説明を Iceberg メタデータにも書きます。テーブルは `comment`、列は `doc` です。Iceberg には翻訳が無いので、データセットの言語の文字列が入ります。

## プロファイル

プロファイルを使うと、Parquet ファイルをダウンロードせずにテーブルの内容を確認できます。コミットの目録で、テーブルの `fdl:profile` に公開先のルートからの相対パス、バイト数、SHA-256 ハッシュがあります。絞り込みには目録のリソース名を使います。次の例では、売上のテーブルの行数と先頭の行を読みます。

```sql
SET VARIABLE profile_path = (
    SELECT r."fdl:profile".path
    FROM (SELECT unnest(resources) AS r
          FROM read_json('<url>/commits/<commit>.json'))
    WHERE r.name = 'sales'
);
SELECT "rows", head
FROM read_json('<url>/' || getvariable('profile_path'));
```

| キー | 内容 |
| --- | --- |
| `rows` | 行数 |
| `head` | 先頭の最大 10 行。ジオメトリ、JSON、バイナリ、入れ子の列を除きます |
| `columns` | 列の名前と型、NULL の数や数値の範囲などの統計情報 |
| `geometry` | 最初のジオメトリ列を集計できた場合に、外接矩形、図形の種類、最大 500 行から抽出した GeoJSON のサンプルが入ります |

数値、文字列、日付、時刻の列では、`values` に値ごとの出現回数が入ります。値が 2,000 種類を超えると、出現回数の多い上位 10 件だけが入ります。この場合、100 万行を超えるテーブルの `distinct_count` は推定値です。

ファイルと列が同じなら、`fdl commit` は前のプロファイルを使います。非表示のテーブルは対象外です。プロファイルを作れなかった場合は警告が出ます。読み取る側では `fdl:profile` があることを確認してから使います。

## ジオメトリの列

ジオメトリの列は、Iceberg v3 の geometry として公開されます。DuckDB の `iceberg` と `spatial` の拡張を読み込むと、`shape` という名前のジオメトリの列に `ST_Area(shape)` などの関数を直接使えます。例は[ジオメトリ列とファイルを参照する列](/ja/guides/geometry-and-assets)を参照してください。

## DuckLake カタログを ATTACH する

DuckLake で作ったデータセットでは、コミットの目録の `fdl:ducklakeCatalog` を確認します。ここにカタログのコピーの場所が記録されています。コピーは最新のスナップショットだけを持ちます。そのデータセットの URL とコミット ID を使います。CSV の例には DuckLake カタログがありません。

[移行の例](/ja/guides/migrating-from-v1)では、`towns-src` で `fdl serve` を実行し、`<url>` に `http://localhost:8001` を指定します。同じディレクトリで `fdl log` を実行して `1.0.1` のコミット ID を確認し、DuckDB でコピーを直接 ATTACH します。

```sql
ATTACH 'ducklake:<url>/commits/<commit>.db' AS lake (READ_ONLY);
```

DuckLake の形式のバージョン 1.0 のカタログなら、DuckDB 2.0 で書いた場合でも、DuckDB 1.5 以降でコピーを開けます。DuckDB 2.0 で新しく作ったカタログはバージョン 1.1 になり、読むには DuckDB 2.0 が必要です。

移行の例では、`SELECT * FROM lake.main.towns;` で 2 行を読みます。
