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

公開 API があるサービスでは、`fdl publish` と `fdl install` の両方に `--registry https://registry.example.org` を付け、URL を接続先に置き換えます。[ストレージのパスに配布](/ja/guides/share)しただけでは、レジストリのカタログには載りません。

## 静的サイトでレジストリを運営する

レジストリ専用のディレクトリと HTTPS の配信先を用意します。初回は空のディレクトリを使います。更新時は、公開中のレジストリ全体を復元してから実行してください。複数のデータセットを扱う場合も、復元から配信まで一度に一つのジョブで処理します。

```sh
fdl publish @example/coffee_shop --tag 1.0.0 --registry https://registry.example.org --output ../registry
```

`--output` を付けると、FDL は配布ファイルとカタログを手元に生成します。初回に自動で割り当てた公開者 ID は、更新後も引き継ぎます。カタログ用のプロジェクトは不要です。

```text
registry/
├── datapackage.json              # データセット一覧
└── example/coffee_shop/
    ├── datapackage.json          # バージョン一覧
    └── versions/1.0.0/
        ├── datapackage.json      # このバージョンのテーブル一覧
        └── tables/
```

1. CI などで `../registry/` の中身を配信します。リリースのファイル、バージョン一覧、データセット一覧の順に配置します。既存のデータセットにバージョンを追加するときは、ルートの一覧は更新しません。公開を停止したバージョンもバージョン一覧に記録を残し、ルートからのリンクを維持します。
2. `https://registry.example.org/example/coffee_shop/datapackage.json` を開きます。`1.0.0` の `path` が `versions/1.0.0/datapackage.json` を指すことを確認します。
3. 別のプロジェクトで次のコマンドを実行します。

```sh
fdl install @example/coffee_shop@1.0.0 --as cafe --registry https://registry.example.org
```

名前でインストールすると、FDL はバージョン一覧を直接開きます。公開者 ID、公開停止の有無、ハッシュを確認し、指定したリリースの `datapackage.json` を取得してハッシュを照合します。固定 URL やロックファイルからリリースを読むときは、どちらの一覧も不要です。
