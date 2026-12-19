---
title: リリースを配布する
description: リリースをバージョンごとに保存し、HTTPS で配布します。
---

[CSV から作った](/ja/guides/csv)郵便番号のデータセット `places` を、別のプロジェクトから取得できるようにします。

## リリースを保存する

`places/` でプレビューを開いている場合は Ctrl+C で終了します。確認したコミットにタグを付け、配布先にデータセット名まで含めて指定します。

```sh
fdl tag 1.0.0
fdl publish ../releases/places --tag 1.0.0
```

`fdl tag` は現在のコミットに名前を付けます。別のコミットを指定する場合は、1 行目を `fdl tag 1.0.0 --commit ID` に置き換えます。

`fdl publish` は指定した版の配布に必要なファイルだけを保存します。スクリプトは再実行しません。[開発履歴の共有](/ja/concepts/versioning)に使う `fdl push` も不要です。

```text
../releases/places/
├── latest
└── versions/
    └── 1.0.0/
        ├── datapackage.json
        ├── profiles/  # 統計を含む場合
        └── tables/
```

この例では手元にファイルを保存しただけです。配布先のアクセス権は変わりません。カタログにも載せる場合は[レジストリへの公開手順](/ja/guides/registry)を参照してください。

## 別のプロジェクトから取得する

利用者にはバージョンを含む `datapackage.json` のパスを渡します。例えば、`releases/` と同じ階層にある空のディレクトリで次のコマンドを実行します。

```sh
fdl install ../releases/places/versions/1.0.0/datapackage.json --as geo
fdl preview
```

表示された URL を開き、SQL エディターで郵便番号を検索します。

```sql
SELECT town FROM geo.main.places WHERE postal_code = '0012345' ORDER BY town;
```

サンプルでは `East` と `West` が返ります。Ctrl+C でプレビューを終了します。

## 過去のバージョンを追加する

`latest` は配布先で既定とする版の目録を指すファイルです。最初の例では `versions/1.0.0/datapackage.json` と記録されます。FDL はバージョン番号の大小を比較しません。

例えば、`1.0.1` の配布後に未配布のタグ `0.9.0` を追加する場合は、`places/` で `--no-latest` を付けます。`latest` は `1.0.1` を指したままです。

```sh
fdl publish ../releases/places --tag 0.9.0 --no-latest
```

`latest` を更新しても、すでに取得した版は変わりません。[利用者が別の版に切り替える](/ja/guides/dependencies#url-やローカルパスで取得した版を切り替える)まで使えるよう、過去のリリースも残します。

## 配布が中断したときは

同じ配布先とタグで `fdl publish` を再実行します。保存済みのファイルは内容が一致すれば再利用し、異なる場合は上書きせずに停止します。データを訂正した場合は、再ビルドして新しいタグを付けます。

配布中に別の人が `latest` を別の版に切り替えると、FDL は保存したリリースを残し、切り替えに失敗したことを通知します。再試行しても相手の変更は上書きしません。

## HTTPS で配布する

[Amazon S3](/ja/integrations/amazon-s3) や [Cloudflare R2](/ja/integrations/cloudflare-r2) で配信する場合は、先に公開先の URL とアクセス権を決めます。Iceberg のメタデータには絶対パスが含まれることがあり、手元のフォルダーをコピーするだけでは元の場所を参照する場合があります。

1. [配布先の構成](/ja/spec/storage)に合わせて、データファイルとメタデータの参照先を確認します。利用者と同じ権限で、削除情報を含む必要なファイルを読めることを確かめます。
2. 参照先を変更したら、影響する `hash` と記載済みの `bytes` を再計算します。統計や添付ファイルも含めて転送・検証し、バージョンごとの `datapackage.json` を上書き禁止で作成します。配布開始時から `latest` が変わっていない場合だけ、最後に更新します。
3. 利用者には固定 URL を渡します。次の例では、先ほどの `fdl install` のパスを HTTPS URL に置き換えています。

```sh
fdl install https://data.example.org/places/versions/1.0.0/datapackage.json --as geo
```

### ファイルの一部を取得できるか確認する

例の URL を、配信中の Parquet ファイルの URL に置き換えます。

```sh
curl -sS -D - -o /dev/null -r 0-3 https://data.example.org/places/versions/1.0.0/tables/main/places/data/part-00001.parquet
```

ステータスが `206` で、`Content-Range` が `bytes 0-3/` で始まることを確認します。`200` の場合はファイル全体が転送されることがあります。
