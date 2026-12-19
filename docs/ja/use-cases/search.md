---
title: サーバーレス検索
---

製品マニュアルの記事一覧を静的サイトとして公開します。読者はブラウザーの SQL エディターで、分類や見出しから記事を探せます。検索は読者の端末で実行するので、サイト側で検索サーバーを運用する必要はありません。

## 記事一覧を作る

```sh
fdl init manual
cd manual
```

次の内容を `manual/articles.csv` に保存します。公開するときは、URL を実際の記事のアドレスに置き換えてください。

```csv
title,category,url
プリンターを接続する,初期設定,https://example.org/setup/printer
スキャナーを接続する,初期設定,https://example.org/setup/scanner
プリンターの紙詰まりを直す,トラブル対応,https://example.org/help/paper-jam
```

[CSV を登録](/ja/guides/csv)してビルドし、プレビューを起動します。

```sh
fdl add articles.csv --table main.articles
fdl build
fdl preview
```

## 分類と見出しで絞り込む

表示された URL を開き、SQL エディターで「初期設定」の記事から見出しに「プリンター」を含むものを探します。

```sql
SELECT title, url
FROM main.articles
WHERE category = '初期設定' AND title LIKE '%プリンター%'
ORDER BY title, url;
```

「プリンターを接続する」の 1 件だけが表示されます。

## 静的サイトとして公開する

ターミナルで Ctrl+C を押してプレビューを終了し、確認した記事一覧にバージョンを付けて[画面とデータを出力](/ja/guides/site)します。

```sh
fdl tag 1.0.0
fdl export --site --tag 1.0.0
```

検索条件に合わない行も含め、記事一覧全体が配布されます。すべての行と列を公開できることを確認し、`site/` の中身を [GitHub Pages](/ja/integrations/github-pages) などで配信します。公開先で同じ SQL を実行し、同じ記事が見つかることを確認します。

## 記事が増えたら

この例の `LIKE` は検索索引を使いません。[HTTP Range](/ja/guides/share) でファイルの一部を取得できても、見出しの列全体を読む場合があります。ブラウザーのキャッシュを無効にして転送量を確認してください。

アプリで本文を全文検索するには、本文もテーブルに含め、検索対象に設定してから [`fdl build`](/ja/reference/profiles) を実行します。設定した検索索引はテーブルと同じコミットに含まれます。アプリでは同じリリースのテーブルと索引を使い、記事を削除したときは両方から消えたことを確認します。
