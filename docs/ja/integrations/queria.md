---
title: queria.io
---

公式 CLI の既定のレジストリは queria.io です。[タグを付けて公開](/ja/guides/registry)すると、queria.io がデータを保存し、公開者のカタログに掲載します。事前に[接続先の設定](/ja/reference/configuration)を確認してください。

## 新しいバージョンを公開する

`@example/coffee_shop@1.0.0` の公開後に `coffee_shop/` のデータを修正したとします。`@example` は自分の公開者名に置き換えます。

```sh
fdl build
fdl tag 1.0.1
fdl publish @example/coffee_shop --tag 1.0.1
```

カタログには両方のバージョンが残ります。`1.0.0` を使っているプロジェクトはそのままです。`cafe` という別名でインストールしたプロジェクトでは、次のコマンドで切り替えます。

```sh
fdl update cafe --from @example/coffee_shop@1.0.1
```

## 複数のレジストリを横断して検索する

queria.io は管理者が許可した FDL 互換レジストリから定期的にメタデータを収集します（Harvesting）。

1. `/datapackage.json` からデータセット一覧を取得します。`fdl:next` があれば、同一オリジンの相対パスをたどって全ページを読みます。
2. データセットごとに `path` が指すバージョン一覧を開きます。例えば `example/coffee_shop/datapackage.json` です。バージョンを追加してもデータセット一覧は変わらないため、毎回確認します。
3. リリースの `datapackage.json` のハッシュと参照先を検証して検索に反映します。公開停止は `fdl:withdrawn` が `true` の場合に限ります。

検索結果には公開元のレジストリを表示します。`--registry` にその URL を指定すると、公開元から直接インストールできます。詳しくは[レジストリのプロトコル](/ja/spec/registry)を参照してください。
