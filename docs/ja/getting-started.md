---
title: はじめての FDL
---

コーヒーショップの売上を SQL で確認し、ブラウザーで検索できる静的サイトを作ります。サンプルデータは FDL に付属しています。アカウント登録も、Python、Rust、データベースサーバーのインストールも不要です。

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

## サンプルから始める

```sh
fdl init --example
cd coffee_shop
```

すでに `coffee_shop/` がある場合は、別の場所で実行してください。次のファイルが作られます。

```text
coffee_shop/
├── datapackage.json
├── README.md
├── .gitignore
├── data/
│   ├── customers.csv
│   ├── products.csv
│   └── orders.csv
└── models/
    └── sales.sql
```

[開発用の datapackage.json](/ja/reference/project) を開くと、`resources` に入力 CSV が 3 件あります。`fdl:build` が指す `models/sales.sql` で注文と商品を結合し、商品ごとの販売数と売上を集計します。

## 売上が多い商品を調べる

```sh
fdl build
fdl sql "SELECT product, units, revenue FROM main.sales ORDER BY revenue DESC"
```

ビルドすると、4 つの表が `dist/` に出力されます。検索結果の `units` は販売数、`revenue` はドル単位の売上です。

```text
product   units  revenue
Latte         3       15
Espresso      4       12
```

販売数は Espresso のほうが多く、売上は Latte のほうが多いことが分かります。

[配布用の dist/datapackage.json](/ja/concepts/datasets) が生成されます。`resources` には `main.sales` を含む 4 件の表が並び、ビルド手順は含まれません。

## ブラウザーで同じ結果を確認する

```sh
fdl preview
```

表示された URL を開き、`main.sales` を選んで SQL エディターで次のクエリを実行します。

```sql
SELECT product, units, revenue FROM main.sales ORDER BY revenue DESC
```

Latte が先頭に表示されたら、ターミナルで Ctrl+C を押してプレビューを終了します。

## 静的サイトを出力する

```sh
fdl export --site
```

プレビューと同じ画面と 4 つの表が `site/` に入ります。この時点ではまだ外部に公開されていません。

```text
site/
├── index.html
├── assets/
└── dataset/
    ├── datapackage.json
    └── tables/
```

HTTP または HTTPS で `site/` の中身だけを配信します。プレビューを停止したままサイトを開き、同じ SQL で結果を確認できます。利用者は FDL をインストールせずに、4 つの表すべてを検索、ダウンロードできます。

## 次のステップ

- [公開したデータセットをレジストリに登録する](/ja/guides/registry)
- [自分の CSV から表を作る](/ja/guides/csv)
- [既存の dbt プロジェクトを使う](/ja/guides/dbt)
- [配布済みのリリースからサイトを作る](/ja/guides/site)
