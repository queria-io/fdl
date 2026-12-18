---
title: レジストリ
---

レジストリは、データセット名とバージョンから配布用の `datapackage.json` を探す仕組みです。公開者はデータを自分のサイトに置いたまま[リリースを登録](/ja/guides/registry)できます。

## レジストリが必要になるとき

データセットを名前で共有するときに使います。例えば `@example/coffee_shop@1.0.0` は、公開者 `@example` のデータセット `coffee_shop` のバージョン `1.0.0` を指します。`datapackage.json` のローカルパスや HTTPS URL から直接開く場合は不要です。

公式 CLI は既定で [Queria](/ja/integrations/queria) を使います。社内用など他の互換レジストリは [`--registry`](/ja/reference/configuration) で指定します。同じ名前でも、レジストリによって公開者が異なる場合があります。

## 登録と同期

`fdl publish` はリリースを配布先に書き出します。名前で共有するには、`fdl registry publish` で[リリースを登録](/ja/guides/registry)します。

[データカタログ](/ja/concepts/catalogs)を公開している組織は、Queria にその URL を登録して自動同期を有効にできます。同期には公開者の許可が必要です。カタログを公開するだけで同期が始まることはありません。

## インストールした後

FDL は `datapackage.json` の URL とハッシュを [datapackage.lock](/ja/spec/lock) に記録します。レジストリを切り替えても、インストール済みのバージョンは変わりません。公開者がファイルを削除すると、登録が残っていても再取得できません。

レジストリを実装する場合は、[レジストリのプロトコル](/ja/spec/registry)を参照してください。
