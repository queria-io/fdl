---
title: はじめての FDL
---

町名の表を作り、郵便番号で検索します。Python、pip、POSIX 互換のシェルを用意してください。インストール後はオフラインで進められます。

## プロジェクトを作る

```sh
pip install fdl-cli
fdl init places
cd places
```

`datapackage.json` を開くと、パッケージ名が `places`、バージョンが `1.0.0` になっています。続きはこのディレクトリで実行します。

## 表を追加する

```sh
mkdir -p data
cat > data/places.csv <<'CSV'
postal_code,town
0012345,East
0012345,West
CSV
fdl add data/places.csv --table main.places --type postal_code=string
```

同じ郵便番号に町が二つあります。`string` を指定すると先頭のゼロを保持できます。[datapackage.json](/ja/reference/project) の `resources[0].schema.fields` で、町名の列 `town` も文字列と判定されたことを確認します。

## ビルドして結果を確かめる

```sh
fdl build
fdl sql "SELECT town FROM main.places WHERE postal_code = '0012345' ORDER BY town"
```

`East`、`West` の順で 2 行が返ります。`fdl preview` で同じ表をブラウザーから確認できます。Ctrl+C で終了します。

```text
dist/
  datapackage.json
  tables/main/places/
    metadata/
    data/
```

ルートの `datapackage.json` は CSV を参照します。生成された `dist/datapackage.json` は同じ表の Iceberg メタデータを参照します。Iceberg の情報から、読み取る Parquet ファイルと適用する削除が決まります。CSV の町名を書き換えてもう一度検索しても、直前にビルドした結果が返ります。次に進む前に CSV を元に戻してください。変更を反映する場合は `fdl build` を実行します。

[このバージョンを配布する](/ja/guides/share) · [プロジェクト設定を確認する](/ja/reference/project)

配布する前に、[表と列に説明を付ける](/ja/guides/metadata) で郵便番号を使うときの注意点を伝えましょう。
