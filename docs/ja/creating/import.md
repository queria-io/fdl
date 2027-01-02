---
title: CSV・Parquet・JSON を取り込む
description: ファイルから表を作り、型を確認してデータを入れ替えます。
---

手元のファイルを表にするには `fdl add` を使います。公開済みのパッケージは[依存先として追加](/ja/using/install)できます。ファイルをそのまま渡したい場合は[名前付きファイル](/ja/creating/resources)にします。

## 売上の表を作る

[CLI をインストール](/ja/introduction/quick-start)して、空のフォルダで次のコマンドを実行します。ここでは POSIX シェルを使います。店舗コードの先頭のゼロを残し、金額は小数点以下 2 桁で保存します。

```sh
fdl init --name shop
printf 'code,amount\n01100,12.50\n13101,9.25\n' > sales.csv
fdl add sales.csv --type code=string --type 'amount=decimal(12,2)'
echo "SELECT * FROM main.sales ORDER BY code" | fdl sql -
```

先頭行に `01100` と `12.50` が表示されます。CSV と JSON は全行を調べて型を推論するため、大きなファイルでは時間がかかります。識別子や金額には取り込み時に型を指定しておくと安心です。Parquet には列の型が記録されています。

## Parquet や JSON を取り込む

試しに、先ほどの 2 行を Parquet に書き出して別の表に取り込みます。手元の Parquet を使う場合は 2 行目のファイル名を置き換えて、その行から実行してください。

```sh
echo "COPY main.sales TO 'backup.parquet' (FORMAT PARQUET)" | fdl sql -
fdl add backup.parquet --name archive.sales
fdl check
```

このまま公開すると両方の表が入ります。元の表だけを残す場合は `fdl remove archive.sales` を実行します。JSON も同じ手順で、たとえば `fdl add orders.json` で取り込めます。ここから[列に説明を付ける](/ja/creating/metadata)か、そのまま[公開する](/ja/publishing/hosts)ことができます。

## 名前と型を決める

`fdl add FILE` は、CSV・JSON・Parquet のファイルをテーブルとして取り込み、テーブルの名前と列を表示します。名前や型を指定せずに取り込めます。テーブルの名前はファイルの名前、スキーマは `main` になり、列の型は値から決まります。自分で決めるときは、名前と型を渡します。

```sh
fdl add orders.csv --name shop.orders --type store=string --type amount=number
```

- `--name` には `TABLE` か `SCHEMA.TABLE` を渡します。たとえば `shop.sales` を指定すると、テーブルは `shop` スキーマに入ります。公開する前に決めてください。名前を変えると、読む人には別のテーブルになります
- `--type` には、`string`・`integer`・`number`・`boolean`・`date`・`datetime`・`time` か、`decimal(10,2)` のような DuckDB の型を渡します
- CSV の列に `01100` のような 0 で始まる数字があると、文字列にします。文字列の列は、テーブルを取り込み直しても文字列のままです

UTF-8 でない文字のファイルは、`--encoding shift_jis` のように文字コードを渡します。

スキーマとテーブルの名前は `[a-z_][a-z0-9_]*` に一致する必要があります。列は、大文字や日本語を含め、ソースの名前のままです。

## 表を入れ替える・削除する

```sh
fdl add sales.csv --replace --type code=string --type 'amount=decimal(12,2)'
```

同名の表があると取り込みは失敗します。表全体を置き換えるには `--replace` を指定します。置換前後の行数と、追加・削除・型変更した列を表示します。同じ列名は ID を維持し、列の追加・削除に対応します。互換性のない型変更は失敗し、表は元のままです。改名時に ID を維持するには DuckLake で `ALTER TABLE` を実行します。ファイルで列名だけを変えると列の削除と追加として扱います。古いコミットの参照先を保つため、DuckLake 側でファイルを独自に削除しないでください。

`fdl remove TABLE` は、テーブルを次のコミットから外します。Parquet ファイルは `tables/` に残り、公開済みのバージョンにもテーブルは残ります。

## 別の作業環境で再開する

初回の取り込みで DuckLake 拡張を読み込み、`.fdl/metadata.db` に作業カタログ、`tables/` にデータを作ります。取り込みで手元の `datapackage.json` は変わりません。両ディレクトリには未公開の作業内容があるので、公開前に削除しないでください。新しい作業環境では `fdl host add` で公開先を登録し、取り込みの前に `fdl ducklake fetch` で最新の作業カタログと必要なファイルを取得します。外部カタログの設定がある場合はそちらを使います。
