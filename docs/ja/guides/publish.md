---
title: データセットを公開する
---

[データセットを作成する](/ja/guides/create) でビルドした `coffee_shop/` から始めます。自分のサイトで公開するか、[queria.io に直接保存する](#queriaio-に直接保存する)かを選べます。

## 共有するバージョンを決める

確認したコミットに [タグ](/ja/concepts/versioning)を付けます。

```sh
fdl tag 1.0.0
```

公開前に、4 つのテーブルと添付ファイルを配布してよいか、ライセンスも含めて確認します。

## 自分のサイトで公開する

カタログとデータを一緒に公開すれば、受け取った人は URL を開くだけでテーブルを閲覧し、SQL を実行できます。queria.io のアカウントは不要です。

```sh
fdl export --site --tag 1.0.0
```

このコマンドは手元に `site/` を作ります。`site/` の中身だけを [GitHub Pages](/ja/integrations/github-pages) などの静的サイトや、HTTPS で配信できるオブジェクトストレージに配置します。

例えば `https://data.example.org/coffee_shop/1.0.0/` に配置したら、プレビューを停止したままその URL を開き、4 つのテーブルが表示されることを確認します。この URL を相手に送れば共有は完了です。

データだけを配布する場合は、[Amazon S3](/ja/integrations/amazon-s3) や [Cloudflare R2](/ja/integrations/cloudflare-r2) に[リリースを配置](/ja/guides/share)できます。

### 別のプロジェクトから使う

手元の DuckDB で分析する人には、`datapackage.json` の URL を渡します。次の例の URL を実際の配信先に置き換え、空のディレクトリで実行します。

```sh
fdl install https://data.example.org/coffee_shop/1.0.0/dataset/datapackage.json
fdl duckdb --ui
```

次の SQL を実行すると、Latte、Espresso の順に並びます。

```sql
SELECT * FROM coffee_shop.main.sales ORDER BY revenue DESC
```

## queria.io のカタログに載せる（任意）

[queria.io](/ja/integrations/queria) に掲載すると、利用者はカタログでデータセットを探し、`fdl install @example/coffee_shop` で取得できます。保存先に合わせて、どちらか一方を選びます。

### 自分のサイトにデータを置いたまま登録する

queria.io で公開者を選び、先ほどの `datapackage.json` の URL を登録します。データは引き続き自分のサイトから配信します。登録したバージョンのファイルは上書きせずに残してください。

### queria.io に直接保存する

自分で配信先を用意せずに公開する場合は、タグを付けた時点からこの手順に進めます。公開権限のあるアカウントで認証し、`coffee_shop/` で `@example` を自分の公開者名に置き換えて実行します。

```sh
fdl publish @example/coffee_shop --tag 1.0.0
```

queria.io がデータを保存し、カタログに掲載します。`pending` が返った場合は[レビューと配信](/ja/guides/registry)が済むまで待ちます。
