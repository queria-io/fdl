---
title: リリースを配布する
description: リリースをバージョンごとに保存し、HTTP で配布します。
---

[はじめての FDL](/ja/getting-started) で作った `places/` ディレクトリで作業します。プレビューが起動中なら Ctrl+C で終了します。

## バージョンごとに保存する

```sh
fdl push ../releases/places
```

FDL はビルド済みのパッケージからバージョンを読み取り、保存先の末尾に追加します。次に `dist/` をビルドしても、利用者は保存済みのリリースを引き続き使えます。

```text
../releases/places/1.0.0/
├── datapackage.json
└── tables/main/places/
    ├── metadata/
    │   ├── 00001.metadata.json
    │   └── …
    └── data/
        └── …
```

利用者に `datapackage.json` のパスを伝えます。この例では `main.places` の参照先を目録からの相対パス `tables/main/places/metadata/00001.metadata.json` に固定しています。利用者は作業用の DuckLake カタログにアクセスせずに Iceberg テーブルを読めます。

## HTTP で配布する

1. 配布先の URL を確定し、転送前に権限を確認します。Iceberg のメタデータやマニフェストには絶対 URI が含まれることがあります。フォルダーをそのまま移すと、参照先が元の場所のまま残る場合があります。
2. 配布先に合わせて Iceberg テーブルを用意し、変更しないファイルを作成または再利用します。固定したスナップショットからマニフェストリスト、マニフェスト、データファイル、適用対象の削除ファイルまで利用者の権限で読み取れるか確認します。実際に検索して期待した行が返ることも確かめます。
3. 目録に記載したメタデータのハッシュを検証し、最後に `datapackage.json` を公開します。`https://data.example.org/places/1.0.0/datapackage.json` のように、バージョンを含む URL を共有します。

バイト範囲の指定に対応しているか確認するには、例の URL をマニフェストにある Parquet データファイルの URI に置き換えてください。

```sh
curl -sS -D - -o /dev/null -r 0-3 https://data.example.org/places/1.0.0/tables/main/places/data/part-00001.parquet
```

ステータスが `206` で、`Content-Range` が `bytes 0-3/` で始まることを確認します。`200` の場合はファイル全体が転送されることがあります。

## 中断した転送を再開する

同じビルド結果で同じ `fdl push` を再実行します。すでに同じ内容のファイルがあればそのまま使い、内容が違えば上書きせずに停止します。データを変更した場合は [datapackage.json](/ja/reference/project) で新しいバージョンを指定してビルドします。古いリリースは依存するプロジェクトのために残します。

次に、[別のプロジェクトでリリースを使います](/ja/guides/dependencies)。
