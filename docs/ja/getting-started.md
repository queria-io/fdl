---
title: Getting Started
---

コーヒーショップのサンプルデータでカタログを作り、URL で共有します。受け取った人は FDL をインストールせずに、ブラウザーでテーブルや列の説明を読めます。カタログの作成にアカウント登録や Python、Rust、データベースサーバーのインストールは不要です。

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

`PATH` を変更したらターミナルを開き直し、バージョンを確認します。

```sh
fdl --version
```

バージョンが違う場合は、macOS・Linux では `command -v fdl`、Windows では `where.exe fdl` で実行ファイルの場所を確認します。

公式インストーラーで導入した FDL の更新には [`fdl self update`](/ja/reference/cli#fdl-self-update)、Homebrew の場合は `brew upgrade fdl` を使います。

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

FDL は 3 つの CSV と 1 つの SQL モデルから 4 つのテーブルを作ります。

1. FDL は `datapackage.json` の `resources` に指定した列の型で CSV を読み込み、`main.customers`（顧客）、`main.products`（商品）、`main.orders`（注文）を作ります。
2. DuckDB で `models/sales.sql` を実行します。注文と商品を `product_id` で結合し、商品ごとに販売数と売上を集計して `main.sales` に保存します。
3. [DuckLake の同じスナップショット](/ja/concepts/storage)から 4 つのテーブルを Iceberg 形式で書き出します。列定義とデータを検証してから `dist/` を更新します。

### ビルド結果を確認する

ビルドに成功すると、FDL は結果をコミットとして保存し、ID を表示します。最新の結果は `dist/` にあります。

| 出力先 | 内容 |
| --- | --- |
| `dist/datapackage.json` | データセット名、各テーブル名、列の定義、テーブルの参照先 |
| `dist/tables/` | 各テーブルを構成するファイルを示す Iceberg メタデータと、データ本体を保存した Parquet ファイル |

[ビルド前後の datapackage.json](/ja/concepts/datasets) で `main.sales` の位置を比べてください。開発用では `fdl:build.models` に、ビルド後はほかの 3 つのテーブルと一緒に `resources` に載っています。利用者は `sales.sql` を実行せずに集計結果を読めます。

このビルドでは元の CSV、SQL、設定を変更せず、結果を手元にだけ保存します。

## データセットのカタログを開く

```sh
fdl preview
```

ターミナルに表示された URL をブラウザーで開くと、`coffee_shop` のコミット ID と 4 つのテーブルが並びます。

`main.sales` を選びます。商品ごとに 1 行あり、`product` は商品名、`units` は販売数、`revenue` はドル単位の売上です。

カタログには列名、型、[テーブルや列の説明](/ja/guides/metadata)が表示されます。[統計とプレビュー](/ja/reference/profiles)があれば、行数、欠損値の数、先頭の数行も確認できます。

### AI エージェントやツールでテーブルと列を調べる

ローカルファイルを読める AI エージェントには、カタログと同じ情報を `dist/datapackage.json` から取得するよう依頼できます。

> `dist/datapackage.json` を読み、テーブルの一覧と、`main.sales` の列名・型を教えてください。列に説明があれば、それも表示してください。

プログラムでは `resources` から `name` が `main.sales` の項目を探し、`schema.fields` を読みます。データ本体を開かずに列名と型がわかります。

### SQL でデータを確認する（任意）

ブラウザーの [SQL エディター](/ja/reference/catalog)で商品を売上順に並べます。FDL.js がテーブル名を解決し、Icebird が SQL を実行します。

```sql
SELECT product, units, revenue FROM main.sales ORDER BY revenue DESC
```

```text
product   units  revenue
Latte         3       15
Espresso      4       12
```

## データセットを URL で共有する

プレビューの URL は手元の端末でのみ使えます。ほかの人と共有するには、カタログとデータを一緒に配布します。

Ctrl+C でプレビューを終了します。確認したコミットに [タグ](/ja/concepts/versioning) `1.0.0` を付けて、カタログとデータを出力します。

```sh
fdl tag 1.0.0
fdl export --site --tag 1.0.0
```

`site/dataset/datapackage.json` の `version` は `1.0.0` です。`site/` にプレビューと同じ画面と 4 つのテーブルが保存されます。このコマンドでは外部に公開されません。

```text
site/
├── index.html
├── assets/
└── dataset/
    ├── datapackage.json
    └── tables/
```

[GitHub Pages](/ja/integrations/github-pages) などに `site/` の中身だけを配置します。配信先が `https://data.example.org/coffee_shop/` の場合、共有する URL は次のとおりです。

- ブラウザーで閲覧する人には `https://data.example.org/coffee_shop/` を渡します。テーブルや列の説明を読み、SQL で検索したり、データをダウンロードしたりできます。
- URL から JSON を読める分析ツールや AI エージェントには `https://data.example.org/coffee_shop/dataset/datapackage.json` を指定します。カタログと同じ 4 つのテーブル名や列の定義を取得できます。

共有する前に、プレビューを停止したまま配信先の URL を開き、4 つのテーブルが表示されることを確認します。

## 次のステップ

- [公開したデータセットをレジストリに登録する](/ja/guides/registry)
- [自分の CSV からテーブルを作る](/ja/guides/csv)
- [既存の dbt プロジェクトを使う](/ja/guides/dbt)
- [配布済みのリリースからサイトを作る](/ja/guides/site)
- [DuckDB からデータセットを直接参照する](/ja/integrations/duckdb)
