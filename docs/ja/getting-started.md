---
title: はじめての FDL
---

CSV から町名の表を作り、郵便番号を指定して SQL で検索します。用意するのは FDL のコマンドラインツールだけです。アカウント登録も、Python、Rust、データベースサーバーのインストールも不要です。

## FDL をインストールする

macOS または Linux で Homebrew を使っている場合は、次のコマンドを実行します。

```sh
brew install queria-io/tap/fdl
```

Windows を使っている場合や Homebrew を使わない場合は、[GitHub Releases](https://github.com/queria-io/fdl/releases/latest) から OS と CPU に合うファイルをダウンロードします。保存先のフォルダーに展開し、`fdl`（Windows では `fdl.exe`）があるディレクトリを `PATH` に追加して、ターミナルを開き直します。

次のコマンドでバージョンが表示されれば、準備完了です。

```sh
fdl --version
```

想定と違うバージョンが表示されたら、macOS・Linux では `command -v fdl`、Windows では `where.exe fdl` で、どの実行ファイルが優先されているか確認します。

## プロジェクトを作る

```sh
fdl init places
cd places
mkdir data
```

FDL が [datapackage.json](/ja/reference/project) を作り、名前を `places`、バージョンを `1.0.0` に設定します。以降のコマンドは `places/` で実行します。

## 表を追加する

テキストエディターで次の 3 行を `data/places.csv` に保存します。

```csv
postal_code,town
0012345,East
0012345,West
```

表に `main.places` という名前を付けます。郵便番号の先頭のゼロを残すため、型に `string` を指定します。

```sh
fdl add data/places.csv --table main.places --type postal_code=string
```

## ビルドして検索する

```sh
fdl build
fdl sql "SELECT town FROM main.places WHERE postal_code = '0012345' ORDER BY town"
```

同じ郵便番号を持つ二つの町が表示されます。

```text
town
East
West
```

ブラウザーで表を確認するには `fdl preview` を実行し、表示された URL を開きます。終了するときは Ctrl+C を押します。

## 次のステップ

手元の `dist/` に配布用のパッケージができました。CSV を編集したら、もう一度 `fdl build` を実行すると変更が反映されます。

- [表と列に説明を付ける](/ja/guides/metadata)
- [リリースを配布する](/ja/guides/share)
- [既存の dbt プロジェクトを使う](/ja/guides/dbt)（プロジェクトの Python 環境が必要です）
