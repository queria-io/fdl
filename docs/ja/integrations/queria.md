---
title: queria.io
---

公式 CLI の既定のレジストリは queria.io です。[タグを付けて公開](/ja/guides/registry)すると、queria.io がデータを保存し、公開者のカタログに掲載します。事前に[接続先の設定](/ja/reference/configuration)を確認してください。

## 自分のサイトで公開したデータセットを登録する

queria.io で公開者を選び、[公開済みのリリース](/ja/guides/share)の `datapackage.json` を指す固定 HTTPS URL を登録します。サイトのトップページや `latest` は指定できません。

queria.io はリリースを検証し、URL とハッシュを記録します。データは元のサイトから配信します。新しいバージョンは別の URL で登録します。掲載の審査中も、元のサイトの公開範囲は変わりません。

## 新しいバージョンを公開する

`@example/coffee_shop@1.0.0` の公開後に `coffee_shop/` のデータを修正したとします。`@example` は自分の公開者名に置き換えます。

```sh
fdl build
fdl tag 1.0.1
fdl publish @example/coffee_shop --tag 1.0.1
```

組織がレビューを必須にしている場合、`fdl publish` は `pending` と提案のコミット ID を返します。queria.io で承認されるまで、利用者が取得できるのは `1.0.0` のままです。

配信が済むと、カタログには両方のバージョンが載ります。`1.0.0` を使っているプロジェクトはそのままです。既定の名前でインストールしたプロジェクトでは、次のコマンドで切り替えます。

```sh
fdl update coffee_shop --from @example/coffee_shop@1.0.1
```

## 複数のレジストリを横断して検索する

queria.io は管理者が許可した FDL 互換レジストリから定期的にメタデータを収集します（Harvesting）。

1. 初回は `/datapackage.json` からすべての参照をたどります。通常はルートから各データセットのバージョン一覧を直接参照します。カタログを階層化することもできます。
2. 各参照の `hash` は、参照先の JSON の元のバイト列から計算した SHA-256（`sha256:` 接頭辞付き）です。次回からは、解決後の URL、識別情報、`hash` が前回の検証結果と一致する部分だけを再利用します。
3. リリースの `datapackage.json` のハッシュと参照先を検証して検索に反映します。公開停止は `fdl:withdrawn` が `true` の場合に限ります。

検索結果には公開元のレジストリを表示します。`--registry` にその URL を指定すると、公開元から直接インストールできます。詳しくは[レジストリのプロトコル](/ja/spec/registry)を参照してください。
