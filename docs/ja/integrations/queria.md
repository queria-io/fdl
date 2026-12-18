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

queria.io と静的レジストリは、どちらも `GET /datapackage.json` でカタログを公開します。queria.io は管理者が許可した FDL 互換レジストリから定期的にカタログを取得します（Harvesting）。各リリースの `datapackage.json` のハッシュと参照先を検証してから検索に反映します。公開停止は `fdl:withdrawn` が `true` のときに反映します。一覧から消えただけでは公開停止とみなしません。

検索結果には公開元のレジストリを表示します。`--registry` にその URL を指定すると、公開元から直接インストールできます。詳しくは[レジストリのプロトコル](/ja/spec/registry)を参照してください。
