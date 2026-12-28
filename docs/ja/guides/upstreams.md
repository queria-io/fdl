---
title: 上流のデータセットとミラー
description: 公開済みのバージョンをフォルダにコピーし、別のデータセットの作成に使ったバージョンを記録します。
---

[はじめての公開](/ja/getting-started) でバージョン `1.1.1` まで公開した `shop` を使います。`shop` で `fdl serve` を起動したまま、別のターミナルで空のフォルダを開きます。このページでは DuckDB 2.0 の CLI を使います。

Git の `user.name` を設定していない場合は、環境変数 `FDL_AUTHOR_NAME` に公開する名前を設定します。

## バージョンをコピーする

`fdl mirror` は 1 回に 1 つのバージョンをコピーします。バージョン `1.0.0` をコピーしてから、同じフォルダに最新のバージョンをコピーします。

```sh
fdl mirror http://localhost:8000/ copy 1.0.0
fdl mirror http://localhost:8000/ copy
cat copy/datapackage.json
```

`copy/datapackage.json` に、コピーした 2 つのバージョンが並びます。各バージョンの `path` がコミットの目録を指します。目録のパスは `copy/` からの相対パスです。Iceberg メタデータと REST カタログは元の公開先の URL を含むため、コピーの対象外です。

- 専用の空のフォルダか、[S3 互換ストレージ](/ja/guides/publishing) の空のプレフィックスを使います。ほかのファイルは置かないでください。
- もう一度実行すると、コピーを更新します。サイズが一致するファイルはスキップします。公開を取り下げたバージョンやデータを削除したバージョンのファイルは、コピー内のほかのバージョンで使うものを除いて削除します。
- FDL が HTTP で読み取るファイル数の既定の上限は 1 分あたり 200 件です。公開先の制限に合わせて `--per-minute` で変更できます。

## ビルドに使うバージョンを固定する

店舗ごとの売上を集計したデータセットを作ります。入力に使う `shop` を上流のデータセットと呼びます。元の公開先の読み取り用 URL を使います。FDL は認証なしでこの URL から読み取り、コミットに URL を記録します。

```sh
mkdir totals && cd totals
fdl init
```

`datapackage.json` の `name` と同じ階層に次の項目を追加します。ほかの項目は残します。

```json
{
  "fdl:upstreams": { "shop": "http://localhost:8000/" }
}
```

ビルドの前に `fdl pin` を実行します。上流の各データセットの最新のバージョンを `.fdl/upstreams.json` に保存し、データセットごとに 1 行ずつ出力します。

```sh
fdl pin > pins.txt
cat pins.txt
```

`FDL_UPSTREAM_SHOP=` の後に、特定のコミットのカタログを指す URL が続きます。この URL をクエリで使うと、ビルド中に新しいバージョンが公開されても入力は変わりません。

```sh
endpoint=$(sed -n 's/^FDL_UPSTREAM_SHOP=//p' pins.txt)
duckdb -c "
INSTALL iceberg; LOAD iceberg;
ATTACH 'x' AS shop (TYPE iceberg, URI '$endpoint',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
COPY (SELECT store, sum(amount) AS total FROM shop.main.sales
      GROUP BY store ORDER BY store) TO 'totals.csv' (HEADER);
"
cat totals.csv
fdl add totals.csv
fdl commit
```

`cat totals.csv` の出力です。

```csv
store,total
Shibuya,2700
Ueno,1750
```

最初のターミナルで Ctrl+C を押して `fdl serve` を停止します。

コミットの目録の `fdl:upstreams` に、上流の各データセットの名前、URL、データセット ID、バージョン、コミット ID、目録のハッシュが入ります。FDL は固定したバージョンを記録します。クエリで実際に使った URL は確認できません。

次のビルドで最新のバージョンを使うには、もう一度 `fdl pin` を実行します。上流のバージョンだけが変わった場合はコミットを作りません。次にデータや説明が変わったときに記録します。

ほかのデータセットで定義した識別子を使うには、同じ形式で `fdl:definitions` にそのデータセットを指定します。`fdl pin` はそのバージョンも記録します。カタログの URL を出力するのは `fdl:upstreams` の分だけです。データと定義を両方使う場合は、両方に指定します。

`fdl:definitions` には、URL が `AWS_ENDPOINT_URL` の下にあれば、非公開のデータセットも指定できます。`fdl pin` は[プッシュ用の認証情報](/ja/guides/publishing)で読み取ります。コミットの目録にはそのデータセットの名前と識別子名が入るため、公開のデータセットでは読者にも見えます。
