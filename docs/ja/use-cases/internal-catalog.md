---
title: 社内データカタログ
---

経理部が月別の売上を社内カタログに掲載します。各部署はカタログで集計期間や金額の単位を確認し、レポートに使うバージョンを選べます。

## 社内レジストリに接続する

ここでは、社内に `fdl publish` を受け付ける[レジストリ](/ja/concepts/registries)があるとします。管理者はカタログ、目録、テーブル、統計などの配信ファイルに閲覧制限を設けます。権限のない人がファイルの URL を直接開いても取得できないことを確認します。

経理担当者とレポートを作る人は、それぞれの端末で経理部の公開者名 `finance` に[接続先を設定](/ja/reference/configuration)します。URL は社内のものに置き換え、社内の手順で認証してください。

```sh
fdl config set finance:registry https://internal.example.org
fdl config get finance:registry
```

表示された URL が社内レジストリを指していることを確認します。この設定はほかの公開者の接続先には影響しません。

## 経理部が売上を掲載する

月ごとの売上を `main.monthly` テーブルの `revenue` 列に記録します。[テーブルと列の説明](/ja/guides/metadata)に集計期間や金額の単位を記載し、売上データのプロジェクトで次のコマンドを実行します。

```sh
fdl build
fdl tag 1.0.0
fdl publish finance/sales --tag 1.0.0
```

`pending` が返った場合は[レビュー待ち](/ja/guides/registry)です。承認後、変更が `main` に取り込まれて配信されると、[社内カタログ](/ja/concepts/catalogs)の `finance/sales` に `1.0.0` が表示されます。

## レポートに使うバージョンを固定する

社内カタログで `finance/sales` を開き、バージョンとテーブルの説明を確認します。レポートのディレクトリで、使うバージョンを指定します。

```sh
fdl install finance/sales@1.0.0
fdl preview
```

表示された URL を開き、SQL エディターで対象期間の売上を合計します。

```sql
SELECT sum(revenue) AS total_revenue FROM sales.main.monthly;
```

ターミナルで Ctrl+C を押してプレビューを終了し、SQL と [datapackage.lock](/ja/spec/lock) を一緒にバージョン管理します。別の端末でも同じ集計を再現できるよう、経理部は配信元に `1.0.0` を残します。各利用者には引き続き閲覧権限が必要です。

## 訂正版で集計し直す

経理部が訂正版 `1.0.1` を掲載しても、レポートで `1.0.0` に固定した `sales` は `fdl update` の対象外です。訂正の影響を調べるには、レポートのコピーで [`--from` を使ってバージョンを切り替えます](/ja/guides/dependencies)。

```sh
fdl update sales --from finance/sales@1.0.1
fdl preview
```

同じ SQL を実行し、元のレポートと合計額を比較します。訂正版を採用する場合は、更新した `datapackage.lock` をレポートと一緒に保存します。
