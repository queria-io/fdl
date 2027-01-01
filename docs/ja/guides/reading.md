---
title: 読む
description: 公開されたデータセットを HTTP 経由で DuckDB、JavaScript、Data Package のツール、認証付き公開先から読む方法。
---

`<url>` には末尾のスラッシュを除いたデータセットの URL を指定します。[はじめての公開](/ja/getting-started)の例では、HTTP Range に対応するサーバーで `site` を配信し、`http://localhost:8000` を使います。

## DuckDB に ATTACH する

バージョンを一覧にし、最新版と `1.1.0` の接続先をそれぞれ確認します。

```sh
fdl log --from <url>
fdl url --from <url>
fdl url --from <url> 1.1.0
```

`fdl url` は `version`、`commit`、検証済みの目録の URL `manifest` を JSON で返します。表がある場合は `catalog` も返します。下の `<latest-catalog>` と `<older-catalog>` に、それぞれ取得した `catalog` の値を指定します。新しい版が公開されても、どちらの URL も同じ版を指します。

DuckDB を起動し、同じセッションで 2 つのカタログに別々の名前を付けて接続します。`shop` の最新のバージョンが `1.1.1` で、固定したバージョンが `1.1.0` の場合、1 つ目のクエリは 4 行、2 つ目は 3 行を返します。

```sql
INSTALL iceberg; LOAD iceberg;

ATTACH 'shop' AS shop (TYPE iceberg, ENDPOINT '<latest-catalog>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
ATTACH 'shop_pinned' AS shop_pinned (TYPE iceberg, ENDPOINT '<older-catalog>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');

SELECT * FROM shop.main.sales;
SELECT * FROM shop_pinned.main.sales;
```

- 新しい版を使うには、再度 `fdl url` を実行し、返されたカタログに接続します。
- 旧版の DuckDB で `main` の表を使う場合は `DEFAULT_SCHEMA 'main'` が必要です。`main` がない場合は省略します。

## オフラインで読む

同じ版を繰り返し集計するときは、最初に空のフォルダを指定して手元に保存します。別のツールで作ったコピーがある場合は新しいフォルダを使い、結果を確認してから読み取り先を切り替えます。

```sh
fdl mirror https://data.example.org/shop shop-copy --version 1.1.0
```

`--version` で公開済みの版番号か一覧にあるコミット ID を指定できます。省略すると現在有効な最新版を選びます。実行結果は `{"commit":"<commit>","files":6}` のような JSON です。接続を切る前に Iceberg 拡張をインストールし、次の `<commit>` を表示された ID に置き換えます。

```sql
LOAD iceberg;
SELECT * FROM iceberg_scan('shop-copy/.fdl-mirror/<commit>/main.sales/metadata/v1.metadata.json');
```

ローカル用の Iceberg メタデータには絶対パスが入ります。フォルダを移動したときは同じコミットを指定して再実行してください。`.fdl-mirror/` は公開しないでください。コピーした REST 応答の参照先は元の公開先のままです。

HTTP(S) または file URL を指定できます。リダイレクトは拒否するので最終 URL を使ってください。非公開のデータは[読み取り用の認証情報](/ja/spec/credentials)を使います。HTTP リクエストは既定で 250 ミリ秒以上の間隔を空けて開始します。公開先の制限に合わせて `--interval-ms` で調節できます。

中断後に再開するときも、ほかの版を選ぶときも、同じフォルダで再実行します。サイズと SHA-256 が一致するファイルは再利用し、途中のファイルは先頭から取り直します。すべての取得とローカル用の表の作成に成功すると、`datapackage.json` が選択した 1 件に切り替わります。公開先で失効した版を含め、以前のファイルは残ります。フォルダのアクセスを制限し、利用終了時に削除してください。

## DuckDB を使わずに読む

テーブルは、公開先の Iceberg REST カタログから読みます。最新のバージョンは `<url>/rest`、特定のバージョンは `<url>/rest/<commit>` です。カタログは静的なファイルなので、形式バージョン 3 に対応した Iceberg の読み手なら、HTTP の GET と Range リクエストだけで読めます。削除した行・列名の変更・型の変更は読み手が反映し、条件に合わないファイルは読み飛ばします。`datapackage.json` を取得する必要はありません。

### JavaScript / ブラウザ（Icebird）

ブラウザ、Cloudflare Workers、Node.js では、[Icebird](https://github.com/hyparam/icebird) のような Iceberg のライブラリを使います。

```js
import { collect, icebergQuery, restCatalogConnect } from "icebird";

const catalog = await restCatalogConnect({ url: "http://localhost:8000/rest" });
const rows = await collect(
  await icebergQuery({ catalog, query: 'SELECT * FROM "main.sales" LIMIT 10' }),
);
console.log(rows);
```

Icebird は DECIMAL を JavaScript の数値で返すため、正確に表せるのは 15 桁程度までです。

### Data Package のツール

コミットの目録にはタイトル、説明、列、ライセンス、依存関係や文書があります。テーブルのデータは上記の Iceberg カタログから読みます。旧形式のテーブルにある `path` や `fdl:files` は使いません。

FDL は分析テーブルの公開とバージョン管理（Parquet + Iceberg v3 + FDL）に責務を絞っています。静的ホスティング上でサブミリ秒のポイント検索や全文検索・空間検索・ベクトル検索を行いたい場合は、[static-db-builder](https://github.com/udus122/static-db-builder) のような静的インデックスビルダーと組み合わせて使います。

## 認証が必要な公開先から読む

HTTP Bearer トークンやカスタムヘッダーが必要な非公開の公開先では、次の方法で認証情報を渡します（[プライベート公開と認証](/ja/guides/authentication)・[認証情報の仕様](/ja/spec/credentials)）。

- `fdl log`・`fdl url`・`fdl diff`・`fdl export` に `--from <url>` と一緒に `FDL_TOKEN=<token>` を渡します
- または `~/.config/fdl/credentials.toml`（パーミッション `0600`）に公開先 URL ごとの認証情報を設定します

DuckDB の認証情報はデータセットの URL に範囲を限定して別途設定します。独自ヘッダーは、別のホストへのリダイレクトがない配信元に限って使用します。

## バージョンを確認する

`fdl log --from <url>` は、バージョンをコミット ID と一緒に一覧にします。同じ内容は `<url>/datapackage.json` の `fdl:version`・`fdl:commit`・`path` にもあります。

```sql
SELECT r."fdl:version" AS version, r."fdl:commit" AS commit, r.path
FROM (SELECT unnest(resources) AS r FROM read_json('<url>/datapackage.json'));
```

最新の有効なバージョンは、`fdl:expired` も `fdl:withdrawn` も付いていないもののうち、番号が最も大きいものです。

## カタログを使わずに 1 つのテーブルを読む

コミットの各テーブルは、決まったパス `catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json` に Iceberg v3 メタデータを持ちます。

```sql
SELECT * FROM iceberg_scan('<url>/catalog/<commit>/main.sales/metadata/v1.metadata.json');
```

## 説明を読む

エントリの `path`（現在の公開先では `datapackage-<commit>.json`）をたどると、題名・説明・キーワード・`fdl:translations` を読めます。

```sql
SELECT r.name, r.title
FROM (SELECT unnest(resources) AS r FROM read_json('<url>/datapackage-<commit>.json'))
WHERE r.type = 'table';
```

正規化された Data Package 2.0 の目録は `fdl export --from <url>` でも取得できます。

`fdl push` は、テーブルと列の題名と説明を Iceberg メタデータにも書きます。テーブルは `comment`、列は `doc` で、データセットの既定言語の文字列が入ります。

## プロファイル

プロファイルを使うと、Parquet ファイルをダウンロードせずにテーブルの内容を確認できます。コミットの目録で、テーブルの `fdl:profile` に公開先のルートからの相対パス、バイト数、SHA-256 ハッシュがあります。テーブル名は常に修飾名（`main.sales` のような `<schema>.<table>`）です。

```sql
SET VARIABLE profile_path = (
    SELECT r."fdl:profile".path
    FROM (SELECT unnest(resources) AS r
          FROM read_json('<url>/datapackage-<commit>.json'))
    WHERE r.name = 'main.sales'
);
SELECT "rows", head
FROM read_json('<url>/' || getvariable('profile_path'));
```

| キー | 内容 |
| --- | --- |
| `rows` | 行数 |
| `head` | 先頭の最大 10 行。ジオメトリ、JSON、バイナリ、入れ子の列を除きます |
| `columns` | 列の名前と型、NULL の数や数値の範囲などの統計情報 |
| `geometry` | 最初のジオメトリ列を集計できた場合に、外接矩形、図形の種類、最大 500 行から抽出した GeoJSON のサンプルが入ります |

数値、文字列、日付、時刻の列では、`values` に値ごとの出現回数が入ります。値が 2,000 種類を超えると、出現回数の多い上位 10 件だけが入ります。この場合、100 万行を超えるテーブルの `distinct_count` は推定値です。

ファイルと列が同じなら、`fdl commit` は前のプロファイルを使います。非表示のテーブルは対象外です。プロファイルを作れなかった場合は警告が出ます。読み取る側では `fdl:profile` があることを確認してから使います。

## ジオメトリの列

ジオメトリの列は、Iceberg v3 の geometry として公開されます。DuckDB の `iceberg` と `spatial` の拡張を読み込むと、`shape` という名前のジオメトリの列に `ST_Area(shape)` などの関数を直接使えます。例は[ジオメトリ列とファイルを参照する列](/ja/guides/geometry-and-assets)を参照してください。

## DuckLake カタログを ATTACH する

DuckLake で作ったデータセットでは、コミットの目録の `fdl:ducklakeCatalog` を確認します。ここにカタログのコピー（`commits/<commit>.db`）が記録されており、最新のスナップショットだけを持ちます。

```sql
ATTACH 'ducklake:<url>/commits/<commit>.db' AS lake (READ_ONLY);
```

DuckLake の形式のバージョン 1.0 のカタログなら、DuckDB 2.0 で書いた場合でも、DuckDB 1.5 以降でコピーを開けます。DuckDB 2.0 で新しく作ったカタログはバージョン 1.1 になり、読むには DuckDB 2.0 が必要です。
