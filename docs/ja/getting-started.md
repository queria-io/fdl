---
title: Getting Started
---

FDL に付属するコーヒーショップのデータから、ブラウザーで表や列の説明を読めるカタログを作ります。最後に、FDL をインストールしていない人にも URL でデータセットを共有する方法を紹介します。アカウント登録も、Python、Rust、データベースサーバーのインストールも不要です。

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

プロジェクト直下の [datapackage.json](/ja/reference/project) には、入力する CSV を `resources` に、実行する SQL ファイルを `fdl:build.models` に指定します。

## データセットをビルドする

```sh
fdl build
```

このサンプルでは、3 つの CSV から 4 つの表ができます。4 つ目の `main.sales` は、ビルド時に SQL で作る集計表です。

1. FDL は `datapackage.json` の `resources` に指定した列の型で CSV を読み込み、`main.customers`（顧客）、`main.products`（商品）、`main.orders`（注文）を作ります。
2. DuckDB で `models/sales.sql` を実行します。注文と商品を `product_id` で結合し、商品ごとに販売数と売上を集計して `main.sales` に保存します。
3. FDL は [DuckLake で管理している 4 つの表](/ja/concepts/storage)を同じ時点で取り出し、配布用の Iceberg テーブルを準備します。すべての表の列定義とデータを検証してから、`dist/` を更新します。

### ビルド結果を確認する

`dist/` を開くと、次のファイルとディレクトリがあります。

| 出力先 | 内容 |
| --- | --- |
| `dist/datapackage.json` | データセット名、バージョン、各表の名前、列の定義、表の参照先 |
| `dist/tables/` | 各表を構成するファイルを示す Iceberg メタデータと、データ本体を保存した Parquet ファイル |

[開発用と配布用の datapackage.json](/ja/concepts/datasets) を見比べてみましょう。開発用では `fdl:build.models` にあった `main.sales` が、配布用ではほかの 3 表と並んで `resources` に載っています。受け取った人は `sales.sql` を実行せずに集計結果を読めます。

元の CSV、SQL、開発用の設定はそのまま残ります。このサンプルでは、ビルドしたデータはまだ手元にしかありません。

## データセットのカタログを開く

```sh
fdl preview
```

ターミナルに表示された URL をブラウザーで開きます。カタログには、データセット `coffee_shop` のバージョン `1.0.0` に含まれる 4 つの表が並びます。

表の一覧から `main.sales` を選びます。まず、1 行が何を表すのかを確認しましょう。この表は商品ごとに 1 行で、`product` は商品名、`units` は販売数、`revenue` はドル単位の売上です。

列名と型は、SQL を書かずに確認できます。[表や列に付けた説明](/ja/guides/metadata)もここに表示されます。[統計とプレビュー](/ja/reference/profiles)があれば、行数や欠損値の数、実際のデータの先頭数行も確認できます。

### AI エージェントやツールで表と列を調べる

カタログに表示された表の一覧や列の定義は、`dist/datapackage.json` にも記録されています。ローカルファイルを読める AI エージェントに、次のように依頼してみましょう。

> `dist/datapackage.json` を読み、表の一覧と、`main.sales` の列名・型を教えてください。列に説明があれば、それも表示してください。

プログラムから調べる場合は、JSON の `resources` から `name` が `main.sales` の項目を探します。その中の `schema.fields` を読むと、データ本体を開かずに列名や型がわかります。

### SQL でデータを確認する（任意）

ブラウザーの [SQL エディター](/ja/reference/catalog)で、売上順に商品を並べてみます。FDL.js が表名を解決し、ブラウザー上の Icebird が SQL を実行します。

```sql
SELECT product, units, revenue FROM main.sales ORDER BY revenue DESC
```

`units` は販売数、`revenue` はドル単位の売上です。

```text
product   units  revenue
Latte         3       15
Espresso      4       12
```

## データセットを URL で共有する

プレビューの URL は自分の端末でのみ使えます。ほかの人にも同じカタログを開いてもらえるように、閲覧画面とデータを一緒に配布します。

ターミナルで Ctrl+C を押してプレビューを終了し、次のコマンドを実行します。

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

[GitHub Pages](/ja/integrations/github-pages) などの静的サイトの配信先に、`site/` の中身だけを配置します。例えば、配信先が `https://data.example.org/coffee_shop/` なら、用途に応じて次の URL を共有します。

- ブラウザーで閲覧する人には `https://data.example.org/coffee_shop/` を渡します。表や列の説明を読み、SQL で検索したり、データをダウンロードしたりできます。
- URL から JSON を読める分析ツールや AI エージェントには `https://data.example.org/coffee_shop/dataset/datapackage.json` を指定します。カタログと同じ 4 つの表の名前や列の定義を取得できます。

共有する前に、プレビューを停止したまま配信先の URL を開き、4 つの表が表示されることを確認します。

## 次のステップ

- [公開したデータセットをレジストリに登録する](/ja/guides/registry)
- [自分の CSV から表を作る](/ja/guides/csv)
- [既存の dbt プロジェクトを使う](/ja/guides/dbt)
- [配布済みのリリースからサイトを作る](/ja/guides/site)
- [DuckDB からデータセットを直接参照する](/ja/integrations/duckdb)
