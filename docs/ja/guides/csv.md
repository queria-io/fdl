---
title: CSV からテーブルを作る
---

郵便番号と町名の CSV から `main.places` というテーブルを作ります。郵便番号は文字列として取り込み、先頭のゼロを残します。

## プロジェクトを作る

`places` という名前のファイルやディレクトリがない場所で実行します。[サンプルプロジェクト](/ja/guides/create)の `coffee_shop/` にいる場合は、先に `cd ..` で一つ上に戻ります。

```sh
fdl init places
cd places
mkdir data
```

`fdl init places` は `places/` に `datapackage.json`、`README.md`、`.gitignore` を作ります。すでにあるディレクトリを使う場合は、その中で引数なしの [`fdl init`](/ja/reference/cli#fdl-init) を実行します。

## CSV を登録する

次の 3 行をテキストエディターで `data/places.csv` に保存します。

```csv
postal_code,town
0012345,East
0012345,West
```

`--table` でテーブル名を、`--type` で列の型を指定します。郵便番号を数値として読み込むと `0012345` が `12345` になるため、`postal_code` には `string` を指定します。

```sh
fdl add data/places.csv --table main.places --type postal_code=string
```

`fdl add` は CSV のパス、テーブル名、列の定義を [datapackage.json](/ja/reference/project) の `resources` に記録します。型を指定しなかった `town` は、CSV の値から文字列と判定されます。

## ビルドして郵便番号を確認する

```sh
fdl build
fdl preview
```

[`fdl build`](/ja/concepts/storage) は登録した CSV を読み込み、列名と型を検証します。成功すると手元にコミットを保存し、`dist/` を更新します。

`fdl preview` が表示した URL をブラウザーで開き、SQL エディターで次のクエリを実行します。

```sql
SELECT postal_code, town
FROM main.places
WHERE postal_code = '0012345'
ORDER BY town;
```

どちらの行も郵便番号が `0012345` と表示されます。

| postal_code | town |
| --- | --- |
| `0012345` | East |
| `0012345` | West |

ターミナルで Ctrl+C を押してプレビューを終了します。

## CSV を更新したときは

行を追加したり値を訂正したりしたら、もう一度 `fdl build` を実行します。同じテーブル名で `fdl add` を再実行するとエラーになります。列名や型も変更した場合は、ビルドの前に `datapackage.json` の `schema.fields` を修正してください。

## 次のステップ

- [スクリプトで CSV を生成する](/ja/guides/scripts)
- [テーブルと列に説明を付ける](/ja/guides/metadata)
- [リリースを配布する](/ja/guides/share)
