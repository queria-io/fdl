---
title: データマーケットプレイス
---

地域別の価格調査を販売する例です。購入前にブラウザーでサンプルを集計し、購入後は全地域を対象に同じ集計ができます。

ここでは、マーケットプレイスが決済と購入者の権限を管理し、購入者専用の [FDL レジストリ](/ja/concepts/registries)を運営しているとします。

## 販売者がサンプルを公開する

販売者は[別々のプロジェクト](/ja/guides/create)でサンプル用の `prices_sample` と販売用の `prices` を作ります。どちらも `main.prices` に地域名（`region`）と価格（`price`、円）を記録し、列名、型、単位をそろえます。

サンプルには公開できる行と列だけを取り込みます。画面で列を隠しても、サイトのファイルから読み取れます。

```sh
cd prices_sample
fdl build
fdl tag 1.0.0
fdl export --site --tag 1.0.0
```

テーブル、統計、索引、添付ファイルに非公開の情報がないことを確認し、[`site/` の中身だけを配信](/ja/guides/site)します。商品ページからこのサイトにリンクします。

## 購入前に集計を試す

サンプルサイトの SQL エディターで次のクエリを実行します。平均価格の計算にはサンプルに含まれる行だけを使います。

```sql
SELECT region, avg(price) AS average_price
FROM main.prices
GROUP BY region
ORDER BY region;
```

## 販売者が購入者専用のレジストリに登録する

以下の `https://market.example.org` と `survey` は、実際のレジストリの URL と販売者のハンドルに置き換えます。`--registry` が購入者専用の配信先を指すことを確認してから、販売者として認証し、サンプルと同じ階層にある販売用のプロジェクトに移ります。

```sh
cd ../prices
fdl build
fdl tag 1.0.0
fdl publish survey/prices --tag 1.0.0 --registry https://market.example.org
```

`pending` が返った場合は、[レビューと配信](/ja/guides/registry)が完了するまで待ちます。

配信サービスは、目録と参照先の各ファイルについて、購入したバージョンへのアクセス権を確認します。販売前に、未購入のアカウントではファイルの URL を直接指定しても取得できないことを確認します。公開する目録やサイトに認証情報を含めないでください。

## 購入したバージョンを使う

購入者はマーケットプレイスの手順で認証し、分析用のディレクトリで[購入したバージョンを取得](/ja/guides/install)します。

```sh
fdl install survey/prices@1.0.0 --registry https://market.example.org
fdl duckdb --ui
```

DuckDB UI では、先ほどの SQL の `FROM main.prices` を `FROM prices.main.prices` に変えて実行します。先頭の `prices` は取得したデータセットの名前です。これで購入した調査全体を集計できます。

配信サービスで閲覧権限を取り消しても、ダウンロード済みのファイルは回収できません。
