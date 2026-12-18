---
title: レジストリに登録する
---

[レジストリ](/ja/concepts/registries)に登録すると、利用者はデータセットを名前で指定できます。ファイルや URL を直接共有する場合、登録は不要です。

## 配布先を確認する

[リリースを配布](/ja/guides/share)し、変更しない HTTPS URL を用意します。[静的サイト](/ja/guides/site)に同梱する場合は、公開先を `--base-url` に指定して出力し、`dataset/` 内の目録を使います。公開者の認証情報がなくても利用者が読めることを確認します。

## URL を登録する

次の例では、二つのドメインと公開者名を自分のものに置き換えます。公開者名の登録権限を持つアカウントでレジストリに認証し、`coffee_shop/` で実行します。バージョンは配布先の `datapackage.json` から読み取ります。

```sh
fdl registry publish @example/coffee_shop --from https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json --registry https://registry.example.org
```

レジストリに送るのはリリースの参照情報だけです。通信が途切れたら同じ内容で再登録します。URL や内容を変更する場合は、新しいバージョンを配布します。

## 別のプロジェクトから確認する

```sh
fdl install @example/coffee_shop@1.0.0 --as cafe --registry https://registry.example.org
fdl preview
```

表示された URL を開き、SQL エディターで次のクエリを実行します。確認後、ターミナルで Ctrl+C を押して終了します。

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC;
```

[datapackage.lock](/ja/spec/lock) で URL とハッシュを確認します。[依存先を更新](/ja/guides/dependencies)しても SQL の別名は `cafe` のままです。同じ接続先を使い続けるには[設定](/ja/reference/configuration)を、既定のサービスを使うには [Queria](/ja/integrations/queria) を参照してください。

## 複数のデータセットをまとめて登録する

データセットのプロジェクトとは別に、[カタログ](/ja/concepts/catalogs)のプロジェクトを作ります。各リリースの URL を一度追加すれば、掲載対象は `datapackage.json` の `resources` に残ります。

```sh
fdl init city-catalog --catalog
cd city-catalog
fdl add https://data.example.org/coffee_shop/versions/1.0.0/datapackage.json
fdl add https://data.example.org/stores/versions/2.0.0/datapackage.json
fdl build
fdl preview
```

ブラウザーで一覧を確認し、Ctrl+C でプレビューを終了します。`fdl export --site` を実行し、`site/` の中身を `https://data.example.org/catalog/` に配置します。これで[DCAT 3 のカタログ](/ja/spec/catalog)を単独で公開できます。

今後追加するリリースも自動で登録する場合は、同期に対応したレジストリにカタログの URL を登録します。次の例では既定の [Queria](/ja/integrations/queria) を使います。

```sh
fdl registry publish @example --from https://data.example.org/catalog/catalog.jsonld
```

新しいリリースを掲載するには、`fdl add URL`、`fdl build`、`fdl export --site` を順に実行し、同じ URL に再配置します。一覧から削除しても、登録済みのバージョンは撤回されません。
