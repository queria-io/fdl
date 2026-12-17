---
title: はじめての FDL
---

CSV から町名の表を作り、郵便番号を指定して SQL で検索します。用意するのは FDL のコマンドラインツールだけです。アカウント登録も、Python、Rust、データベースサーバーのインストールも不要です。

## FDL をインストールする

以下の方法から一つ選びます。公式インストーラーは OS と CPU に合う実行ファイルを取得し、チェックサムを検証してからユーザー専用のディレクトリに保存します。管理者権限は不要です。

### macOS・Linux

```sh
curl -fsSL https://fdl.queria.io/install.sh | sh
```

### Windows（PowerShell）

```powershell
irm https://fdl.queria.io/install.ps1 | iex
```

### Homebrew

```sh
brew install queria-io/tap/fdl
```

### 手動でインストールする

[GitHub Releases](https://github.com/queria-io/fdl/releases/latest) から OS と CPU に合うアーカイブをダウンロードして展開します。`fdl`（Windows では `fdl.exe`）があるディレクトリを `PATH` に追加します。

### インストールを確認する

`PATH` を変更した場合は、ターミナルを開き直します。次のコマンドでバージョンが表示されれば、準備完了です。

```sh
fdl --version
```

想定と違うバージョンが表示されたら、macOS・Linux では `command -v fdl`、Windows では `where.exe fdl` で、どの実行ファイルが優先されているか確認します。

公式インストーラーで導入した CLI は [`fdl self update`](/ja/reference/cli#fdl-self-update) で更新できます。Homebrew で導入した場合は `brew upgrade fdl` を使います。

## プロジェクトを作る

```sh
fdl init places
```

FDL は新しいディレクトリに次の 3 ファイルを作ります。

```text
places/
├── datapackage.json
├── README.md
└── .gitignore
```

パッケージの説明は `README.md` に書きます。`.gitignore` は作業用の `.fdl/` と生成物の `dist/`、`site/` を Git の管理対象から除外します。

[datapackage.json](/ja/reference/project) には、パッケージ名、初期バージョン、空のリソース一覧が入ります。

```json
{
  "name": "places",
  "version": "1.0.0",
  "resources": []
}
```

既存のディレクトリで始める場合は、その中で [`fdl init`](/ja/reference/cli#fdl-init) を引数なしで実行します。ディレクトリ名がパッケージ名になります。次の手順の `cd places` は省略してください。

## 表を追加する

プロジェクトに移動し、CSV を置くためのディレクトリを作ります。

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

## ブラウザーで確認して静的サイトを作る

```sh
fdl preview
```

表示された URL を開き、表を選ぶと、ブラウザーでも同じ SQL を実行できます。Ctrl+C でプレビューを終了します。

```sh
fdl export --site
```

[プレビューと同じ画面](/ja/guides/site)とデータが `site/` に入ります。このディレクトリを静的サイトとして配信すれば、利用者もブラウザーで SQL を実行できます。

## 次のステップ

手元の `dist/` に配布用のパッケージができました。CSV を編集したら、もう一度 `fdl build` を実行すると変更が反映されます。

- [表と列に説明を付ける](/ja/guides/metadata)
- [リリースを配布する](/ja/guides/share)
- [既存の dbt プロジェクトを使う](/ja/guides/dbt)（プロジェクトの Python 環境が必要です）
