---
title: レジストリに登録する
---

[レジストリ](/ja/concepts/registries)に登録すると、利用者は URL の代わりに名前を指定できます。ファイルや URL を直接共有する場合は登録を省略できます。

## 配布先を確認する

[リリースを配布](/ja/guides/share)し、変更しない HTTPS URL を用意します。[静的サイト](/ja/guides/site)に同梱する場合は、公開先を `--base-url` に指定して出力し、`dataset/` 内の目録を使います。公開者の認証情報がなくても利用者が読めることを確認します。

## URL を登録する

次の例では、二つのドメインと公開者名を自分のものに置き換えます。公開者名の登録権限を持つアカウントでレジストリに認証し、バージョン `1.0.0` のプロジェクトで実行します。

```sh
fdl push @example/coffee_shop --from https://data.example.org/coffee_shop/1.0.0/datapackage.json --registry https://registry.example.org
```

送信するのはリリースの参照情報です。ファイルは配布先に残ります。通信が途切れたら同じ登録を再試行できます。URL や内容を変更するときは、新しいバージョンを配布します。

## 別のプロジェクトから確認する

```sh
fdl install @example/coffee_shop@1.0.0 --as cafe --registry https://registry.example.org
fdl preview
```

表示された URL を開き、SQL エディターで次のクエリを実行します。確認後はターミナルで Ctrl+C を押してプレビューを終了します。

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC;
```

[datapackage.lock](/ja/spec/lock) で URL とハッシュを確認します。[依存先を更新](/ja/guides/dependencies)しても SQL の別名は `cafe` のままです。同じ接続先を使い続けるには[設定](/ja/reference/configuration)を、既定のサービスを使うには [Queria](/ja/integrations/queria) を参照してください。
