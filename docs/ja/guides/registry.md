---
title: レジストリに公開する
---

データセットを[レジストリ](/ja/concepts/registries)に公開すると、[カタログ](/ja/concepts/catalogs)に自動で掲載されます。利用者は名前とバージョンを指定してインストールできます。

## サンプルを公開する

[Getting Started](/ja/getting-started) で `1.0.0` のタグを付けた `coffee_shop/` を使います。配布するテーブル、ファイル、ライセンスを確認します。公開権限のあるアカウントで認証し、`@example` を自分の公開者名に置き換えてください。[既定のレジストリ](/ja/reference/configuration)は [queria.io](/ja/integrations/queria) です。

```sh
fdl publish @example/coffee_shop --tag 1.0.0
```

FDL はタグが指すリリースをレジストリの保存先に転送します。レジストリは `datapackage.json` と参照先のファイルを検証してから掲載します。開発履歴は送りません。通信が途切れたら同じタグで再試行できます。内容を変更するときは新しいバージョンを付けます。

## 別のプロジェクトから確認する

```sh
fdl install @example/coffee_shop@1.0.0 --as cafe
fdl preview
```

表示された URL を開き、SQL エディターで次のクエリを実行します。確認後、ターミナルで Ctrl+C を押して終了します。

```sql
SELECT product, revenue FROM cafe.main.sales ORDER BY revenue DESC;
```

[datapackage.lock](/ja/spec/lock) で URL とハッシュを確認します。[依存先を更新](/ja/guides/dependencies)しても SQL の別名は `cafe` のままです。

## 別のレジストリを使う

`fdl publish` と `fdl install` の両方に `--registry https://registry.example.org` を付け、URL を接続先に置き換えます。[ストレージのパスに配布](/ja/guides/share)しただけでは、レジストリのカタログには載りません。
