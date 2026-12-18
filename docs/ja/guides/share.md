---
title: リリースを配布する
description: リリースをバージョンごとに保存し、HTTP で配布します。
---

[CSV からテーブルを作る](/ja/guides/csv) で作った `places/` ディレクトリで作業します。プレビューが起動中なら Ctrl+C で終了します。

## バージョンごとに保存する

```sh
fdl tag 1.0.0
fdl push ../releases/places --tag 1.0.0
```

`fdl tag` は現在のコミットに名前を付けます。`fdl push` はそのコミットに必要なファイルだけを転送し、`version` が `1.0.0` の `datapackage.json` を最後に書き込みます。モデルの再実行や履歴の転送はありません。`dist/` を再ビルドしても、保存済みのリリースは変わりません。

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

## レビュー用に転送する

アクセス範囲は保存先の権限で決まります。レビュー用に特定のコミットだけを転送するには、非公開の保存先を用意し、`fdl push ../review/places --commit ID` の `ID` を対象のコミット ID に置き換えます。

承認されたコミットを配布する場合は、上のタグ付けを `fdl tag 1.0.0 --commit ID` に置き換えます。レビュー中に別のビルドが完了しても、対象は変わりません。

## HTTP で配布する

1. 配布先の URL を決め、転送前に権限を確認します。Iceberg メタデータやマニフェストに絶対 URI があると、フォルダーを移しても元の場所を参照します。
2. 配布先に合わせて Iceberg テーブルを用意し、変更しないファイルを作成または再利用します。固定したスナップショットからマニフェストリスト、マニフェスト、データファイル、適用対象の削除ファイルまで利用者の権限で読み取れるか確認します。実際に検索して期待した行が返ることも確かめます。
3. 目録に記載したメタデータのハッシュを検証し、最後に `datapackage.json` を公開します。`https://data.example.org/places/1.0.0/datapackage.json` のように、バージョンを含む URL を共有します。

バイト範囲の指定に対応しているか確認するには、例の URL をマニフェストにある Parquet データファイルの URI に置き換えてください。

```sh
curl -sS -D - -o /dev/null -r 0-3 https://data.example.org/places/1.0.0/tables/main/places/data/part-00001.parquet
```

ステータスが `206` で、`Content-Range` が `bytes 0-3/` で始まることを確認します。`200` の場合はファイル全体が転送されることがあります。

## 中断した転送を再開する

同じタグを指定して `fdl push` を再実行します。すでに同じ内容のファイルがあればそのまま使い、内容が違えば上書きせずに停止します。データを変更した場合は、再ビルドして[新しいタグ](/ja/concepts/versioning)を付けます。古いリリースは依存するプロジェクトのために残します。

次に、[別のプロジェクトでリリースを使います](/ja/guides/dependencies)。
