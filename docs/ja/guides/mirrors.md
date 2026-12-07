---
title: ミラー
description: データセットを別のホストにコピーし、最新に保ち、コピーから読む方法。
---

ミラーは、別のホストに置いたデータセットのコピーです。バージョンとデータファイルは変わらないので、まだ無いファイルをコピーし、そのあと ref をコピーすれば済みます。

## コピーする

push と同じ順にコピーします。そうすれば、ミラーの読み手が、まだ揃っていないバージョンを ref からたどることはありません。

1. ミラーに無い `tables/` の下のデータファイルと `assets/` の下のアセット
2. ミラーに無い `versions/` の下のバージョンのフォルダ。各フォルダで `version.json` を最後に
3. 変わっていれば `fdl.json`
4. `refs/`、`HEAD`、`refs.json`

```bash
aws s3 sync s3://origin/towns/tables/   s3://mirror/towns/tables/
aws s3 sync s3://origin/towns/assets/   s3://mirror/towns/assets/
aws s3 sync s3://origin/towns/versions/ s3://mirror/towns/versions/
aws s3 cp   s3://origin/towns/fdl.json  s3://mirror/towns/fdl.json
aws s3 sync s3://origin/towns/refs/     s3://mirror/towns/refs/ --delete
aws s3 cp   s3://origin/towns/HEAD      s3://mirror/towns/HEAD
aws s3 cp   s3://origin/towns/refs.json s3://mirror/towns/refs.json
```

ミラーは元のバージョンを同じ ID で持ちます。ツールは、共通するバージョンから、2 つの URL が同じデータセットだと判定できます。

`fdl mirror` は、これを 1 つのコマンドで行います。fdl が読める元（`https://`・`s3://`・フォルダ）から、書ける置き場へコピーします。コピーするのは、元の既定のブランチが指すバージョンと、そのバージョンが使うデータファイル・アセットで、順序は上と同じです。もう一度実行すると、元の新しいバージョンに合わせます。あるファイルは飛ばすので、新しいファイルだけをコピーします。元へのファイルの要求は 1 分に 200 回までに間引くので（`--per-minute`）、トークンなしで配信するホストの IP ごとの上限の中でコピーできます。`--prune` で、コピーしたバージョンが使わないファイルをミラーから消します。

```bash
export AWS_ENDPOINT_URL=https://<account>.r2.cloudflarestorage.com   # R2 のとき
fdl mirror https://data.example.org/towns/ s3://mirror/towns/
```

ミラーは読むためのものです。元とミラーの両方に push すると、別々の履歴ができてしまいます。

## ミラーから読む

メタデータには、書き手がデータファイルを公開した場所（元のデータフォルダ）が絶対 URL で記録されています。ミラーの読み手は、代わりにミラーのデータフォルダを DuckDB に渡します。

```sql
ATTACH 'ducklake:https://mirror.example.org/towns/versions/019a3c4e-…/metadata.db' AS towns (
  DATA_PATH 'https://mirror.example.org/towns/tables/', OVERRIDE_DATA_PATH true, READ_ONLY
);
```

`OVERRIDE_DATA_PATH true` を付けないと、DuckDB はメタデータに記録されたのと違うデータの場所を使いません。読み手は元でも常にこの 2 つを付けるので、同じ文がルートを変えるだけでどこでも動きます。

## コピーしたものを確かめる

`version.json` にはメタデータの大きさと sha256 があります。ミラーは、メタデータをコピーするたびに確かめられます。Parquet ファイルは UUID で名前が付き、自分のチェックサムを持ち、DuckLake はメタデータにファイルの大きさを記録しています。

`version.json` は誰でも書けるので、チェックサムで分かるのはコピーが記録と合っていることだけで、記録が元から来たことまでは分かりません。

## 保持期間を過ぎたバージョンと取り下げたデータ

元がバージョンの保持期間を終わらせると、ミラーは次にコピーするときに、`expired.json` が増え、メタデータが消えたことに気づきます。`expired.json` をコピーし、元が消したメタデータを消してください。残しておくと、元がもう出していないバージョンをミラーが出し続けます。

`"reason": "withdrawn"` の `expired.json` は、公開してはいけないデータを元が取り下げたことを意味します。メタデータと、`deleted` にあるデータファイル・アセットを、待たずに消してください。それらのオブジェクトをどこからもコピーし直さないでください。`fdl withdraw <mirror> --objects expired.json --yes` がこれを行います。
