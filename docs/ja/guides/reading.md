---
title: 読む
description: 公開されたデータセットを HTTP 経由で DuckDB、JavaScript、Data Package のツール、認証付き公開先から読む方法。
---

公開されたデータセットは HTTP で読みます。このページでは、公開先の読み取り用 URL（`https://data.example.org/shop` など）を `<url>` と書きます。末尾のスラッシュを除いた URL に置き換えてください。[はじめての公開](/ja/getting-started)の `shop` を使う場合は、`shop` で `fdl serve` を実行し、別のターミナルで `<url>` に `http://localhost:8000` を指定します。

## DuckDB に ATTACH する

`fdl url --sql` は、データセットを DuckDB に ATTACH する文を出力します。バージョンを一覧にし、最新のバージョンと `1.1.0` を読む SQL をそれぞれ表示します。ほかのデータセットでは、一覧からバージョンを選び、そのスキーマ名とテーブル名をクエリに使います。

```sh
fdl log --from <url>
fdl url --sql --from <url>
fdl url --sql --from <url> 1.1.0
```

出力された文は、公開先の Iceberg REST カタログに接続します。`fdl` がなくても、DuckDB で直接この文を書けます。最新のバージョンには `/rest`、特定のバージョンには `/rest/<commit>` を使います。`<commit>` は `fdl log` または[バージョンの一覧](#バージョンを確認する)で確認したコミット ID に置き換えます。

DuckDB を起動し、同じセッションで 2 つのカタログに別々の名前を付けて接続します。`shop` の最新のバージョンが `1.1.1` で、固定したバージョンが `1.1.0` の場合、1 つ目のクエリは 4 行、2 つ目は 3 行を返します。

```sql
INSTALL iceberg; LOAD iceberg;

ATTACH 'shop' AS shop (TYPE iceberg, ENDPOINT '<url>/rest',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');
ATTACH 'shop_pinned' AS shop_pinned (TYPE iceberg, ENDPOINT '<url>/rest/<commit>',
    AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none', DEFAULT_SCHEMA 'main');

SELECT * FROM shop.main.sales;
SELECT * FROM shop_pinned.main.sales;
```

- `/rest` は、`ATTACH` した時点の最新のバージョンを指します。リーダーはその応答を 60 秒キャッシュすることがあります。新しいバージョンを読むには、もう一度 ATTACH します
- DuckDB 2.0 より前では、スキーマ `main` のテーブルを見つけるために `DEFAULT_SCHEMA 'main'` が必要です。`fdl url --sql` は、`main` にテーブルのあるバージョンならこれを追加します。`main` スキーマの無いデータセットでは追加しないでください。DuckDB 2.0 は、既定のスキーマが存在しないと ATTACH を拒否します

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

目録 `<url>/datapackage-<commit>.json` は、バージョンの説明です。タイトル・説明・ライセンス・列・関係・依存・文書を記録した、標準の Data Package 2.0 です。削除した行や列の変更が無く、Parquet ファイルをそのまま読めるテーブルには `path` もあるため、[Frictionless](https://framework.frictionlessdata.io/) などのツールで開けます。

```python
import urllib.request, json, polars as pl

base = "http://localhost:8000/"
catalog = json.loads(urllib.request.urlopen(base + "datapackage.json").read())
latest = [r for r in catalog["resources"] if "fdl:expired" not in r and "fdl:withdrawn" not in r][-1]
manifest = json.loads(urllib.request.urlopen(base + latest["path"]).read())

sales = next(r for r in manifest["resources"] if r["name"] == "main.sales")
paths = [sales["path"]] if isinstance(sales["path"], str) else sales["path"]
urls = [base + p for p in paths]
df = pl.read_parquet(urls)
print(df)
```

`path` の無いテーブルは、Iceberg 経由でだけ読めます。`fdl:files` は読まないでください。`fdl` のコマンドが使う内部の記録で、今後のリリースで出力をやめることがあります。

FDL は分析テーブルの公開とバージョン管理（Parquet + Iceberg v3 + Data Package 2.0）に責務を絞っています。静的ホスティング上でサブミリ秒のポイント検索や全文検索・空間検索・ベクトル検索を行いたい場合は、[static-db-builder](https://github.com/udus122/static-db-builder) のような静的インデックスビルダーと組み合わせて使います。

## 認証が必要な公開先から読む

HTTP Bearer トークンやカスタムヘッダーが必要な非公開の公開先では、次の方法で認証情報を渡します（[プライベート公開と認証](/ja/guides/authentication)・[認証情報の仕様](/ja/spec/credentials)）。

- `fdl log`・`fdl url`・`fdl diff`・`fdl export` に `--from <url>` と一緒に `FDL_TOKEN=<token>` を渡します
- または `~/.config/fdl/credentials.toml`（パーミッション `0600`）に公開先 URL ごとの認証情報を設定します

認証が必要な公開先に対して `fdl url --sql --from <url>` を実行すると、その公開先のカタログ・メタデータ・データファイルのすべてに効く DuckDB の `CREATE SECRET` 文も出力します。生のトークンは出力せず、プレースホルダー（`<FDL_TOKEN>`、独自ヘッダーでは `<ヘッダー名>`）を書きます。DuckDB で実行するときに、実際の値へ置き換えてください。公開先が別のホストへリダイレクトすると、DuckDB は独自ヘッダーをリダイレクト先にも送ります。独自ヘッダーは、ファイルを自分で配信するホストにだけ使ってください。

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

エントリの `path`（FDL 0.51 の公開先では `datapackage-<commit>.json`）をたどると、題名・説明・キーワード・`fdl:translations` を読めます。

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
