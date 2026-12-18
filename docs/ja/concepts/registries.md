---
title: レジストリ
---

レジストリはデータセットをバージョンごとに保管し、[静的データベース](/ja/concepts/static-database)として配布します。公開したデータセットは、そのレジストリの[カタログ](/ja/concepts/catalogs)に自動で載ります。

## 名前とバージョンで共有する

例えば `@example/coffee_shop@1.0.0` は、公開者 `@example` が配布する `coffee_shop` のバージョン `1.0.0` です。[公開者](/ja/guides/registry)が新しいバージョンを追加しても、この名前で元のリリースを取得できます。

公式 CLI は既定で [queria.io](/ja/integrations/queria) を使います。組織が運営する FDL 互換レジストリを使う場合は、公開時と取得時に同じ[レジストリを指定](/ja/reference/configuration)します。同じ名前でも公開元が異なる場合があります。

インストールすると、FDL は公開者 ID、バージョン、配布用 `datapackage.json` の URL とハッシュを[ロックファイル](/ja/spec/lock)に記録します。

## 静的ファイルで運営する

[セルフホストの手順](/ja/guides/registry)で生成したファイルを HTTPS で配信します。利用者は queria.io と同じ[読み取り手順](/ja/spec/registry)で、2 つの `datapackage.json` を順番に開きます。

1. `/example/coffee_shop/datapackage.json` で `1.0.0` の配布先とハッシュを確認します。
2. `versions/1.0.0/datapackage.json` を開き、テーブル名と Iceberg メタデータの場所を取得します。

ルートの `/datapackage.json` はカタログの閲覧と Harvesting にだけ使います。新しいバージョンを公開すると、FDL は `coffee_shop` のバージョン一覧を更新し、[カタログに新しいハッシュを記録](/ja/concepts/catalogs)します。

## 直接配布する場合

共有フォルダーやストレージに[直接配布](/ja/guides/share)したリリースは URL やパスで開けます。レジストリのカタログには載りません。
