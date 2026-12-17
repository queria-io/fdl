---
title: リリースを配布する
description: リリースをバージョンごとに保存し、HTTP で配布します。
---

[はじめに](/ja/getting-started) で作った `places/` ディレクトリで作業します。プレビューが起動中なら Ctrl+C で終了します。

## バージョンごとに保存する

```sh
fdl push ../releases/places
```

FDL はビルド済みのパッケージからバージョンを読み取り、保存先の末尾に追加します。次に `dist/` をビルドしても、利用者は保存済みのリリースを引き続き使えます。

```text
../releases/places/1.0.0/
├── datapackage.json
└── places.parquet
```

別の端末に `1.0.0/` ディレクトリを丸ごとコピーし、相手に `datapackage.json` のパスを伝えます。`main.places` の項目には、このファイルから見た `places.parquet` の相対パスが入っています。移動するときは中のファイルの配置を保ちます。

## HTTP で配布する

1. 配布先に `/places/1.0.0/` などの新しいパスを用意します。データを送る前に、そのパスを読み取れる人の範囲を確認します。
2. 先に `places.parquet` をアップロードします。利用者の権限で読み取れることを確認してから、最後に `datapackage.json` をアップロードします。
3. `https://data.example.org/places/1.0.0/datapackage.json` のように、バージョンを含む URL を共有します。

Parquet ファイルの一部を読み取るクライアントを使う場合は、配布先がバイト範囲の指定に対応しているか確認します。URL は実際の配布先に置き換えてください。

```sh
curl -sS -D - -o /dev/null -r 0-3 https://data.example.org/places/1.0.0/places.parquet
```

ステータスが `206` で、`Content-Range` が `bytes 0-3/` で始まることを確認します。`200` の場合はファイル全体が転送されることがあります。

## 中断した転送を再開する

同じビルド結果で同じ `fdl push` を再実行します。すでに同じ内容のファイルがあればそのまま使い、内容が違えば上書きせずに停止します。データを変更した場合は [datapackage.json](/ja/reference/project) で新しいバージョンを指定してビルドします。古いリリースは依存するプロジェクトのために残します。

次に、[別のプロジェクトでリリースを使います](/ja/guides/dependencies)。
