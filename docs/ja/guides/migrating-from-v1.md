---
title: FDL 0.x からの移行
description: Python CLI で書いたデータセットを、同じ公開先と同じデータファイルのまま、FDL 2 の配置で公開します。
---

FDL 0.x（Python CLI）は、DuckLake のメタデータファイルのバージョンを `versions/` の下に置き、現在のバージョンを `refs/heads/main` に書きます。FDL 2 は、Iceberg メタデータとバージョンの一覧を公開します。このページでは、既存のデータセットを新しい配置で公開します。データファイルは今の場所のまま使い、コピーしません。

2 つの配置は、同じ公開先に置けます。`refs/heads/main` を読む人は引き続き読めます。ただし、Python CLI でも書き続けない限り、新しいバージョンは届きません。

## 変わること

| | FDL 0.x | FDL 2 |
| --- | --- | --- |
| 読む人が最初に読むもの | `refs/heads/main` | バージョンの一覧 `datapackage.json` |
| バージョンの実体 | DuckLake カタログ `versions/<ID>/metadata.db` | `commits/<ID>.json` と、`catalog/<ID>/` の下の Iceberg メタデータ |
| 問い合わせる方法 | DuckDB の `ducklake` 拡張 | Apache Iceberg のリーダー。DuckLake カタログのコピーが `commits/<ID>.db` にあります |
| バージョンの呼び方 | ID、ブランチ、タグ | ID、または `1.2.0` のような番号 |
| 書き込む先 | `fdl clone` で作った作業用のメタデータファイル | データセットのディレクトリの DuckLake カタログ。`fdl fetch` で取得します |
| データセットのソース | 無し。公開先がデータセットそのものです | `datapackage.json` を持つデータセットのディレクトリ。バージョン管理に入れます |

FDL 2 には、ブランチ、タグ、マージがありません。

## 1. データセットのディレクトリを作る

```sh
export FDL_AUTHOR_NAME=Alice
mkdir towns-src && cd towns-src
fdl init --name towns
```

作者名と既存のデータセット名を指定します。この例では、ローカルのデータセット `towns` を使います。`main.towns` テーブルにはコード、名前、人口の順に列があり、最初は 1 行だけ入っています。

## 2. 現在のカタログを取得する

`refs/heads/main` が指すバージョンの、固定されたメタデータを、データセットのディレクトリにコピーします。データセットがフォルダ `../towns` にある場合は、次のとおりです。

```sh
cp "../towns/versions/$(cat ../towns/refs/heads/main)/metadata.db" metadata.db
```

S3 互換ストレージのデータセットでは、バケットに使っているツールで、同じ 2 つのファイルをダウンロードします。

## 3. カタログと公開先を書く

どちらも `datapackage.json` に追加します。

```json
"fdl:ducklake": { "catalog": "metadata.db", "path": "tables/" },
"fdl:publish": {
  "local": { "url": "http://localhost:8001/", "store": "../towns" }
}
```

- `path` は、データセットのルートから見たデータファイルの場所です。FDL 0.x は `tables/` に書きます
- `store` は既存のデータセットの場所、`url` はそれを配信している URL です

## 4. commit・push・publish

データファイルは公開先にあり、データセットのディレクトリにはありません。そのため、コミットで公開先を指定します。FDL は公開先のファイルを読み、ハッシュを記録してプロファイルを作ります。

```sh
fdl commit --to local -m "Publish in the new layout"
fdl push
fdl publish
```

```
warning: datapackage.json/licenses: the dataset has no license
first commit: 1 table
01a2ab75-30bd-7242-bcaa-7d560bef1618
pushed 01a2ab75-30bd-7242-bcaa-7d560bef1618 to http://localhost:8001/
published 01a2ab75-30bd-7242-bcaa-7d560bef1618 as 1.0.0
```

公開先には両方の配置があります。FDL 0.x のファイルは変更されません。

```
towns/
  fdl.json  HEAD  refs/  refs.json  versions/     FDL 0.x
  datapackage.json  releases/  commits/  catalog/  FDL 2
  assets/  profiles/  rest/  index.html            FDL 2
  tables/main/towns/ducklake-….parquet             read by both
```

## 5. 次のバージョンをビルドする

手元のコピーを未使用のファイル名で別の場所に移します。`fdl fetch` は最新の公開済みカタログを `metadata.db` に書き込みます。同名のファイルがあると停止します。

```sh
mv metadata.db ../towns-original.db
fdl fetch
```

```
fetched the DuckLake catalog of 1.0.0
```

`towns-src` で DuckDB を起動し、`/abs/path/towns/tables/` を `../towns/tables/` の絶対パスに置き換えます。行を追加したら `.quit` で終了し、シェルのコマンドを実行します。

```sql
ATTACH 'ducklake:metadata.db' AS lake (
  DATA_PATH '/abs/path/towns/tables/', OVERRIDE_DATA_PATH true,
  DATA_INLINING_ROW_LIMIT 0
);
INSERT INTO lake.main.towns VALUES (13104, 'Shinjuku', 349385);
```

```sh
id=$(fdl commit --to local -m "Add Shinjuku")
fdl push "$id"
fdl publish "$id"
```

```
warning: datapackage.json/licenses: the dataset has no license
patch  main.towns: data changed, 1 to 2 rows
pushed 01a2ab75-7a68-75ac-997b-b50437d7fd3f to http://localhost:8001/
published 01a2ab75-7a68-75ac-997b-b50437d7fd3f as 1.0.1
```

## 説明と宣言

`fdl table` で書いた主キーなどの宣言は、以前のバージョンからは読み込まれません。データセットのディレクトリの説明ファイルに書いてください。

```yaml
# docs/towns.fdl.yml
$schema: https://fdl.queria.io/schemas/table/v1.json
table: main.towns
title: Towns
primary_key: [code]
```

[データセットを説明する](/ja/guides/publishing#データセットを説明する)を見てください。

## 両方の配置が公開先にある間

- `fdl expire` は、その公開先での実行を拒否します。`versions/` の下のバージョンが、同じデータファイルを読んでいる可能性があるためです
- `fdl withdraw` は、`versions/` の下のバージョンを確認しないことを警告します。それらは Python CLI で取り下げてください
- FDL 2 で書いたバージョンは、`refs/heads/main` を動かしません。以前の配置を読む人に最新のデータを届けるには、Python CLI でも公開してください

## DuckLake カタログを ATTACH する

`towns-src` で `fdl serve` を実行します。別のターミナルで同じディレクトリに移動し、`fdl log` を実行します。`<towns-commit>` を `1.0.1` のコミット ID に置き換えて、DuckDB で次の SQL を実行します。

```sql
ATTACH 'ducklake:http://localhost:8001/commits/<towns-commit>.db' AS towns (READ_ONLY);
SELECT * FROM towns.main.towns;
```

コミットの目録の `fdl:ducklakeCatalog` が、このコピーを指します。コピーは最新のスナップショットだけを持ちます。

DuckLake の形式のバージョン 1.0 のカタログなら、DuckDB 2.0 で書いた場合でも、DuckDB 1.5 以降でコピーを開けます。DuckDB 2.0 で新しく作ったカタログはバージョン 1.1 になり、読むには DuckDB 2.0 が必要です。
