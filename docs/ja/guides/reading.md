---
title: 読む
description: 公開されたデータセットの最新のバージョンか固定したバージョンを DuckDB で読み、テーブルと説明を確認します。
---

公開されたデータセットは HTTP で読みます。このページでは、公開先の読み取り用 URL（`https://data.example.org/shop` など）を `<url>` と書きます。

## データセットを ATTACH する

`fdl url --sql` は、データセットを DuckDB に ATTACH する文を出力します。1 つ目のコマンドの文は最新のバージョンを、2 つ目の文はバージョン 1.2.0 を読みます。

```sh
fdl url --sql --from <url>
fdl url --sql --from <url> 1.2.0
```

この文は、どの公開先も配信する Iceberg REST カタログに接続します。`fdl` が無い環境では、自分で書いてください。`/rest` が最新のバージョン、`/rest/<commit>` が 1 つのバージョンです。

```sql
INSTALL iceberg; LOAD iceberg;

ATTACH 'shop' AS shop (TYPE iceberg, ENDPOINT '<url>/rest',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none');
ATTACH 'shop_pinned' AS shop_pinned (TYPE iceberg, ENDPOINT '<url>/rest/<commit>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none');

SELECT * FROM shop.main.sales;
SELECT * FROM shop_pinned.main.sales;
```

- `/rest` は、`ATTACH` した時点の最新のバージョンを指します。リーダーはその応答を 60 秒キャッシュすることがあります。新しいバージョンを読むには、もう一度 ATTACH します
- DuckDB 2.0 より前では、スキーマ `main` のテーブルを見つけるために、`ATTACH` に `DEFAULT_SCHEMA 'main'` を追加します。`fdl url --sql` は、`main` にテーブルのあるバージョンならこれを追加します。`main` スキーマの無いデータセットでは追加しないでください。DuckDB 2.0 は、既定のスキーマが存在しないと ATTACH を拒否します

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

## ジオメトリの列

ジオメトリの列は、Iceberg v3 の geometry として公開されます。DuckDB の `iceberg` と `spatial` の拡張を読み込むと、`shape` という名前のジオメトリの列に `ST_Area(shape)` などの関数を直接使えます。

## DuckLake カタログを ATTACH する

DuckLake で作ったデータセットは、コミットごとにカタログのコピーを持ちます。読む人は、そのまま ATTACH できます。

```sql
ATTACH 'ducklake:<url>/commits/<commit>.db' AS shop (READ_ONLY);
```

コミットの目録の `fdl:ducklakeCatalog` が、このコピーを指します。コピーは最新のスナップショットだけを持ちます。

DuckLake の形式のバージョン 1.0 のカタログなら、DuckDB 2.0 で書いた場合でも、DuckDB 1.5 以降でコピーを開けます。DuckDB 2.0 で新しく作ったカタログはバージョン 1.1 になり、読むには DuckDB 2.0 が必要です。
