---
title: dbt で作成した表を公開する
description: dbt で作成した DuckLake の表を FDL パッケージに含める手順。
---

dbt の出力先を DuckLake に設定し、公開する表だけを専用のカタログに作ります。ここでは `fdl init` を実行済みのフォルダに dbt プロジェクトがあり、DuckLake のカタログが `metadata.db` にあるものとします。

```sh
dbt build
fdl config ducklake metadata.db --path tables/
fdl check
fdl status
```

`--path` は公開先で使うデータの接頭辞です。設定は手元に保存されます。次回からは dbt のビルド後に `fdl check` と `fdl status` で変更を確認します。

表や列の説明とキーは任意の [記述ファイル](/ja/guides/metadata) に書きます。dbt の情報を活用する場合は、ビルド側で `target/manifest.json` から `*.fdl.yml` を生成してください。SQL を配布する場合は配布してよいファイルだけを `resources` に明記します。

初回にローカルフォルダを公開先にする例です。

```sh
fdl host add ../site
fdl publish -m "Monthly sales"
```
