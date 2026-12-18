---
title: リリースを配布する
description: リリースをバージョンごとに保存し、HTTP で配布します。
---

[CSV からテーブルを作る](/ja/guides/csv) で作った `places/` ディレクトリで作業します。プレビューが起動中なら Ctrl+C で終了します。

## 共同でレビューする場合

`main` で `fdl push ../private/places` を実行し、チーム専用のリポジトリに履歴を送ります。レビュー担当者は `fdl clone --repository ../private/places review` で `main` を取得し、`review/` で `fdl preview --commit ID` を実行します。`ID` は確認するコミットの ID です。

`fdl push` と `fdl pull` は現在のブランチだけを同期し、履歴が分岐している場合は停止します。作業を分けるには `fdl branch correction` でブランチを作り、切り替えます。コミット後は `fdl switch main` で戻り、`fdl merge correction` で統合します。データセットでは早送りできる場合だけ統合できます。

## バージョンごとに保存する

リモートリポジトリがなくても、手元のコミットを配布できます。レビューしたコミットを指定する場合は、最初の行を `fdl tag 1.0.0 --commit ID` に変えてください。

```sh
fdl tag 1.0.0
fdl publish ../releases/places --tag 1.0.0
```

`fdl tag` は現在のコミットに名前を付けます。`fdl publish` はそのコミットに必要なファイルだけを転送し、`version` が `1.0.0` の `datapackage.json` を書き込みます。スクリプトの再実行や履歴の転送はありません。`dist/` を再ビルドしても、保存済みのリリースは変わりません。

`fdl publish` は配布用のファイルが揃ってから `latest` に `versions/1.0.0/datapackage.json` と書き込みます。過去のリリースを追加するときは `--no-latest` を付けてください。アクセス権は配布先で設定します。カタログに載せるには、データセット名を指定して[レジストリに公開](/ja/guides/registry)します。

以下は配布用に独立したファイルを作った例です。開発用と配布用の保存先が同じでも、ファイル全体を利用者に渡せて、内容と保持期間を保証できる場合だけ[データファイルを再利用](/ja/spec/storage)します。

```text
../releases/places/versions/1.0.0/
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

1. 配布先の URL を決め、転送前に権限を確認します。Iceberg メタデータやマニフェストに絶対 URI があると、フォルダーを移しても元の場所を参照します。
2. 配布先に合わせて Iceberg テーブルを用意し、変更しないファイルを作成または再利用します。固定したスナップショットからマニフェストリスト、マニフェスト、データファイル、適用対象の削除ファイルまで利用者の権限で読み取れるか確認します。実際に検索して期待した行が返ることも確かめます。
3. 目録に記載したメタデータのハッシュを検証し、`datapackage.json` を公開してから `latest` を更新します。`https://data.example.org/places/versions/1.0.0/datapackage.json` のように、バージョンを含む URL を共有します。

バイト範囲の指定に対応しているか確認するには、例の URL をマニフェストにある Parquet データファイルの URI に置き換えてください。

```sh
curl -sS -D - -o /dev/null -r 0-3 https://data.example.org/places/versions/1.0.0/tables/main/places/data/part-00001.parquet
```

ステータスが `206` で、`Content-Range` が `bytes 0-3/` で始まることを確認します。`200` の場合はファイル全体が転送されることがあります。

## 中断した転送を再開する

同じタグを指定して `fdl publish` を再実行します。再試行で `latest` が古いリリースに戻ることはありません。すでに同じ内容のファイルがあればそのまま使い、内容が違えば上書きせずに停止します。データを変更した場合は、再ビルドして[新しいタグ](/ja/concepts/versioning)を付けます。古いリリースは依存するプロジェクトのために残します。

次に、[別のプロジェクトでリリースを使います](/ja/guides/dependencies)。
