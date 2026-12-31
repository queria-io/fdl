---
title: 読む
description: 公開されたデータセットを HTTP 経由で DuckDB、軽量な Parquet / Data Package ライブラリ、認証付き公開先から読む方法。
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

## DuckDB を使わずに読む（軽量な Static Database）

FDL 2.0 の公開先は、ルート直下に標準の Data Package 2.0 の目録（`datapackage.json` と `datapackage-<commit>.json`）と Parquet ファイルを置きます。HTTP GET と Range リクエストを送れる環境であれば、DuckDB や Iceberg リーダーが無くてもデータセットを読めます。

1. `<url>/datapackage.json` を取得し、有効なエントリ（`fdl:expired`・`fdl:withdrawn` が無いもの）を選びます
2. そのエントリの `path`（`datapackage-<commit>.json` など）をたどってコミット目録を取得します
3. `resources[].path`（存在する場合）または `resources[].fdl:files[].path` から Parquet ファイルを読みます。`lower`/`upper` の統計境界を使えば、条件に合わないファイルをスキップできます

### Python（Polars / PyArrow / Frictionless）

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

削除行が無く物理 Parquet の列構成が `schema.fields` と一致するテーブルでは `resources[].path` が出力されるため、[Frictionless](https://framework.frictionlessdata.io/) のような標準の Data Package 2.0 ツールでも `<url>/datapackage-<commit>.json` をそのまま開けます。

### JavaScript / ブラウザ（hyparquet）

ブラウザ、Cloudflare Workers、Node.js では、`<url>/datapackage-<commit>.json` を取得し、`fdl:files[].lower` / `upper` でファイルを絞り込んでから、[hyparquet](https://github.com/hyparam/hyparquet) のような純 JS リーダーで HTTP Range リクエスト経由で必要な行グループだけを読み込めます。

```js
import { asyncBufferFromUrl, parquetReadObjects } from "hyparquet";

const base = "http://localhost:8000/";
const catalog = await (await fetch(base + "datapackage.json")).json();
const latest = catalog.resources.filter((r) => !r["fdl:expired"] && !r["fdl:withdrawn"]).at(-1);
const manifest = await (await fetch(base + latest.path)).json();
const sales = manifest.resources.find((r) => r.name === "main.sales");

const file = await asyncBufferFromUrl({ url: base + sales["fdl:files"][0].path });
const rows = await parquetReadObjects({ file });
console.log(rows);
```

削除ファイル（`fdl:files[].deletes`）があるテーブルや列名変更前のファイルが残るテーブル（`resources[].path` が省略されるテーブル）は、位置削除とフィールド ID 解決を正しく適用するため Apache Iceberg（`catalog/<commit>/<schema>.<table>/metadata/v1.metadata.json`）経由で読んでください。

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

エントリの `path`（FDL 2.0 の公開先では `datapackage-<commit>.json`）をたどると、題名・説明・キーワード・`fdl:translations` を読めます。

```sql
SELECT r.name, r.title
FROM (SELECT unnest(resources) AS r FROM read_json('<url>/datapackage-<commit>.json'))
WHERE r."fdl:files" IS NOT NULL;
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
