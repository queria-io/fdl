---
title: データカタログ
---

市の人口統計は毎月、公共施設一覧は移転や新設のたびに更新するとします。それぞれを独立した FDL プロジェクトで管理すれば、人口統計だけを更新するときに施設一覧をビルドし直す必要はありません。

市のサイトに両方を掲載するには、別のカタログプロジェクトを作ります。`fdl add` で各リリースの URL を一度追加すると、[カタログの datapackage.json](/ja/reference/project#カタログの定義) に保存されます。掲載内容の変更はこのファイルの差分でレビューできます。

## データセットとカタログの違い

| 操作 | データセット | カタログ |
| --- | --- | --- |
| 初期化 | `fdl init population` | `fdl init city-catalog --catalog` |
| `fdl add` | CSV を追加 | リリースの URL を追加 |
| `fdl build` | テーブルを作成 | [DCAT 3 の一覧](/ja/spec/catalog)を生成 |
| `fdl preview` | テーブルや列を確認 | 掲載するデータセットを確認 |
| `fdl export --site` | テーブルの閲覧画面を出力 | データセットの一覧ページを出力 |

## カタログを公開する

`fdl build` は各リリースの名前とバージョンを読み取り、`dist/catalog.jsonld` にまとめます。テーブルのデータは元の配布先に残ります。

`fdl export --site` で生成した `site/` を[静的サイトとして配信](/ja/guides/registry)します。人口統計を更新したら、新しいリリースの URL だけを追加し、再ビルドしてサイトを更新します。

## データセットを探す

市のサイトを開いた人は、一覧からデータセットを選びます。テーブルや列の説明を確認するには、各プロジェクトの [`fdl preview` や `fdl export --site` で開ける画面](/ja/reference/catalog)を使います。

市が [Queria に同期を設定](/ja/integrations/queria)すると、ほかの自治体のデータセットと一緒に検索できます。名前とバージョンから配布先を特定するのは[レジストリ](/ja/concepts/registries)の役割です。
