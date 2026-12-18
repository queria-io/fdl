---
title: CSV からテーブルを作る
---

新しいプロジェクトで、郵便番号の先頭のゼロを残して CSV を取り込みます。サンプルを試した場合は、先に `coffee_shop/` の親ディレクトリに戻ります。

## プロジェクトを作る

```sh
fdl init places
```

FDL が作成するファイルは次の 3 つです。

```text
places/
├── datapackage.json
├── README.md
└── .gitignore
```

データセットの説明は `README.md` に書きます。`.gitignore` は作業用の `.fdl/` と生成物の `dist/`、`site/` を Git の管理対象から除外します。

[datapackage.json](/ja/reference/project) には、データセット名、初期バージョン、空のリソース一覧が入ります。

```json
{
  "name": "places",
  "version": "1.0.0",
  "resources": []
}
```

既存のディレクトリでは、引数なしで [`fdl init`](/ja/reference/cli#fdl-init) を実行します。ディレクトリ名がデータセット名になります。次の `cd places` は省略してください。

`resources` が空の間は Data Package 2.0 の要件を満たしません。最初の CSV を追加すると、`fdl add` が `resources` に入力を記録し、`$schema` に [2.0 のプロファイル](https://datapackage.org/profiles/2.0/datapackage.json)を設定します。

## テーブルを追加する

プロジェクトに移動し、CSV 用のディレクトリを作ります。

```sh
cd places
mkdir data
```

テキストエディターで次の 3 行を `data/places.csv` に保存します。

```csv
postal_code,town
0012345,East
0012345,West
```

テーブルに `main.places` という名前を付けます。郵便番号の先頭のゼロを残すため、型に `string` を指定します。

```sh
fdl add data/places.csv --table main.places --type postal_code=string
```

## ビルドして検索する

```sh
fdl build
fdl preview
```

表示された URL をブラウザーで開き、SQL エディターで次のクエリを実行します。

```sql
SELECT town FROM main.places WHERE postal_code = '0012345' ORDER BY town
```

同じ郵便番号を持つ二つの町が表示されます。

```text
town
East
West
```

ターミナルで Ctrl+C を押してプレビューを終了します。

## 次のステップ

配布用のデータセットは `dist/` にあります。CSV を編集したら、`fdl build` を再実行して変更を反映します。

- [テーブルと列に説明を付ける](/ja/guides/metadata)
- [リリースを配布する](/ja/guides/share)
- [既存の dbt プロジェクトを使う](/ja/guides/dbt)（プロジェクトの Python 環境が必要です）
