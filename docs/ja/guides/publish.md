---
title: データセットを公開する
---

[作成したデータセット](/ja/guides/create)を、自分のサイトか [queria.io](#queriaio-に直接公開する) で公開します。ここでは `coffee_shop/` で作業します。

## バージョンを付ける

4 つのテーブルと添付ファイルの内容やライセンスを確認し、公開できるコミットに[タグ](/ja/concepts/versioning)を付けます。

```sh
fdl tag 1.0.0
```

これで現在のコミットを `1.0.0` として指定できます。まだデータは手元にあります。

## 自分のサイトで公開する

ブラウザーでテーブルを閲覧できる[静的サイト](/ja/guides/site)を作ります。ほかのプロジェクトからも `fdl install` で取得できるように、`--base-url` に公開先の HTTPS URL を指定します。例の URL は実際の公開先に置き換え、末尾に `/` を付けてください。

```sh
fdl export --site --tag 1.0.0 --base-url https://data.example.org/coffee_shop/1.0.0/
```

コマンドは手元に `site/` を作ります。[GitHub Pages](/ja/integrations/github-pages) などで `site/` の中身だけを指定した URL に配置します。公開先を変える場合は、新しい URL で出力し直します。

公開したページを開き、4 つのテーブルが表示されることを確認します。閲覧する人には、このページの URL を共有します。

### 別のプロジェクトから取得する

手元で分析する人には、公開したサイトの `dataset/datapackage.json` の URL を渡します。空のディレクトリで、次の URL を実際のものに置き換えて実行します。

```sh
fdl install https://data.example.org/coffee_shop/1.0.0/dataset/datapackage.json
fdl duckdb --ui
```

DuckDB UI で次の SQL を実行し、売上データを確認します。

```sql
SELECT * FROM coffee_shop.main.sales ORDER BY revenue DESC;
```

### queria.io のカタログにも載せる（任意）

[queria.io](/ja/integrations/queria) で公開者を選び、上の `dataset/datapackage.json` の固定 URL を登録します。掲載後もデータは自分のサイトから配信します。登録したファイルは残し、新しいバージョンは別の URL で登録します。

## データだけを配布する

閲覧画面が不要なら、`fdl publish` で[リリースをストレージに配布](/ja/guides/share)できます。[Amazon S3](/ja/integrations/amazon-s3) や [Cloudflare R2](/ja/integrations/cloudflare-r2) への配布だけでは、レジストリのカタログには載りません。

## queria.io に直接公開する

queria.io にデータを保存する場合は、タグを付けたらそのまま公開できます。自分のサイトは不要です。

[公開先の設定](/ja/reference/configuration)が `queria.io` であることを確認し、公開権限のあるアカウントで認証します。`coffee_shop/` で `example` を自分の公開者名に置き換えて実行します。

```sh
fdl publish example/coffee_shop --tag 1.0.0
```

`fdl publish` は指定したバージョンのデータと説明を送ります。開発履歴は送りません。`pending` とコミット ID が返った場合は、[レビューと配信](/ja/guides/registry)が済むとカタログに載ります。

掲載後は、ほかの人も `fdl install example/coffee_shop@1.0.0` で同じバージョンを取得できます。
