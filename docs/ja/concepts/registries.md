---
title: レジストリ
---

レジストリはデータセットをバージョンごとに保管し、[静的データベース](/ja/concepts/static-database)として配布します。公開したデータセットは、そのレジストリの[カタログ](/ja/concepts/catalogs)に自動で載ります。

## 名前とバージョンで共有する

例えば `@example/coffee_shop@1.0.0` は、公開者 `@example` が配布する `coffee_shop` のバージョン `1.0.0` です。[公開者](/ja/guides/registry)が新しいバージョンを追加しても、この名前で元のリリースを取得できます。

公式 CLI は既定で [queria.io](/ja/integrations/queria) を使います。組織が運営する FDL 互換レジストリを使う場合は、公開時と取得時に同じ[レジストリを指定](/ja/reference/configuration)します。同じ名前でも公開元が異なる場合があります。

インストールすると、FDL は公開者 ID、バージョン、配布用 `datapackage.json` の URL とハッシュを[ロックファイル](/ja/spec/lock)に記録します。

## 直接配布する場合

共有フォルダーやストレージに[直接配布](/ja/guides/share)したリリースは URL やパスで開けます。レジストリのカタログには載りません。
