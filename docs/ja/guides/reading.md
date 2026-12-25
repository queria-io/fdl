---
title: 読む
description: 公開されたデータセットの最新のバージョンか固定したバージョンを DuckDB で読み、テーブルと説明を確認します。
---

公開されたデータセットは HTTP で読みます。このページでは、公開先の読み取り用 URL（`https://data.example.org/shop` など）を `<url>` と書きます。

## バージョンを確認する

バージョンの一覧は `<url>/datapackage.json` です。各項目は、バージョン番号を `fdl:version`、コミット ID を `fdl:commit` に持ちます。

```sql
SELECT r."fdl:version" AS version, r."fdl:commit" AS commit
FROM (SELECT unnest(resources) AS r FROM read_json('<url>/datapackage.json'));
```

最新のバージョンは、番号が最も大きいものです。

## 1 つのテーブルを読む

コミットの各テーブルは、決まったパスに Iceberg メタデータを持ちます。この方法は、Web サーバーの後ろのローカルのフォルダを含め、どの公開先でも使えます。

```sql
INSTALL iceberg; LOAD iceberg;

SELECT * FROM iceberg_scan('<url>/catalog/<commit>/main.sales/metadata/v1.metadata.json');
```

パスは、`catalog/<commit>/` の下の `<schema>.<table>/metadata/v1.metadata.json` です。

## データセットをカタログとして ATTACH する

S3 互換ストレージの公開先は、静的な Iceberg REST カタログも配信します。最新のバージョンを読むには `/rest` を、バージョンを固定するには `/rest/<commit>` を ATTACH します。

```sql
ATTACH 'shop' AS shop (TYPE iceberg, ENDPOINT '<url>/rest',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none');
ATTACH 'shop_pinned' AS shop_pinned (TYPE iceberg, ENDPOINT '<url>/rest/<commit>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none');

SELECT * FROM shop.main.sales;
SELECT * FROM shop_pinned.main.sales;
```

- `/rest` は、`ATTACH` した時点の最新のバージョンを指します。リーダーはその応答を 60 秒キャッシュすることがあります。新しいバージョンを読むには、もう一度 ATTACH します
- DuckDB 2.0 より前では、スキーマ `main` のテーブルを見つけるために、`ATTACH` に `DEFAULT_SCHEMA 'main'` を追加します。`main` スキーマの無いデータセットでは追加しないでください。DuckDB 2.0 は、既定のスキーマが存在しないと ATTACH を拒否します
- ローカルのフォルダには REST カタログがありません。`iceberg_scan` を使ってください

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

データセットのカタログが DuckDB のデータベースファイルの場合、読む側には、そのファイルを書いた DuckDB と同じか、それより新しい DuckDB が必要です。たとえば、DuckDB 2.0 が書いたカタログのファイルは、DuckDB 1.5 では開けません。
