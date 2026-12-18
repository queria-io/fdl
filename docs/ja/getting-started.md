---
title: Getting Started
---

公開されたデータセットをプロジェクトに追加し、ブラウザーでテーブルを開きます。後半では、同じデータセットを CSV から作って共有します。

> このページは開発中の CLI 向けです。`@example/coffee_shop` は説明用の名前です。公開済みのサンプルを利用できない場合は、FDL のインストール後に[同梱の CSV からデータセットを作る](#同梱の-csv-からデータセットを作る)へ進んでください。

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

## 公開データセットをインストールする

コーヒーショップの売上を分析するプロジェクト `report` を作ります。`@example/coffee_shop@1.0.0` は、[レジストリ](/ja/concepts/registries)に公開されたサンプルの名前とバージョンに置き換えてください。

```sh
fdl init report
cd report
fdl install @example/coffee_shop@1.0.0 --as cafe
```

`cafe` はこのプロジェクトで使う別名です。FDL は選んだバージョンと参照先を [datapackage.lock](/ja/spec/lock) に記録します。公開者が新しいバージョンを出しても、[依存先を更新](/ja/guides/dependencies)するまで `report` は同じデータを使います。

## インストールしたテーブルを開く

```sh
fdl preview
```

表示された URL をブラウザーで開き、[カタログ](/ja/reference/catalog)で `cafe` の `main.sales` を選びます。商品ごとに 1 行あり、列名や型を確認できます。公開者が作成したテーブルをそのまま使えるので、`fdl build` は不要です。

SQL エディターでは、テーブル名の先頭に `cafe.` を付けます。販売数（`units`）と売上（`revenue`、ドル単位）を売上順に表示してみましょう。

```sql
SELECT product, units, revenue FROM cafe.main.sales ORDER BY revenue DESC
```

```text
product   units  revenue
Latte         3       15
Espresso      4       12
```

Ctrl+C でプレビューを終了します。ここまでで、公開データを使う準備は完了です。

## 同梱の CSV からデータセットを作る

ここからは公開者の作業です。`report/` にいる場合は `cd ..` で親ディレクトリに戻ります。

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
└── data/
    ├── customers.csv
    ├── products.csv
    ├── orders.csv
    └── sales.csv
```

[datapackage.json](/ja/reference/project) の `resources` に 4 つの CSV が並びます。`sales.csv` には商品ごとの販売数と売上を集計した結果が入っています。

## データセットをビルドする

```sh
fdl build
```

1. FDL は `resources` で指定した列の型に従って CSV を読み込みます。
2. `main.customers`（顧客）、`main.products`（商品）、`main.orders`（注文）、`main.sales`（売上）の 4 つのテーブルを作ります。
3. [DuckLake の同じスナップショット](/ja/concepts/storage)から 4 つのテーブルを Iceberg 形式で書き出します。列定義とデータを検証してから `dist/` を更新します。

### ビルド結果を確認する

ビルドに成功すると、FDL は結果をコミットとして保存し、ID を表示します。最新の結果は `dist/` にあります。

| 出力先 | 内容 |
| --- | --- |
| `dist/datapackage.json` | データセット名、各テーブル名、列の定義、テーブルの参照先 |
| `dist/tables/` | 各テーブルを構成するファイルを示す Iceberg メタデータと、データ本体を保存した Parquet ファイル |

[ビルド前後の datapackage.json](/ja/concepts/datasets) で `main.sales` の `path` を比べてください。開発用では `data/sales.csv`、ビルド後は Iceberg メタデータを指します。元の CSV と設定は変わりません。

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

- [データセットをレジストリに公開する](/ja/guides/registry)
- [自分の CSV からテーブルを作る](/ja/guides/csv)
- [外部ツールでデータを作る](/ja/guides/scripts)
- [既存の dbt プロジェクトを使う](/ja/integrations/dbt)
- [配布済みのリリースからサイトを作る](/ja/guides/site)
- [DuckDB からデータセットを直接参照する](/ja/integrations/duckdb)
