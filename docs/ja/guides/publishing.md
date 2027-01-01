---
title: 公開する
description: fdl init から fdl publish までの各手順、S3 互換ストレージの公開先、テーブルと列の説明。
---

公開は、データセットのディレクトリで行う 3 つの手順です。

| 手順 | コマンド | 変更するもの |
| --- | --- | --- |
| データセットを作る | `fdl init` | データセットのディレクトリ |
| テーブルを追加するか作る | `fdl table add`、または DuckLake でのビルド | データセットのディレクトリ |
| バージョンを公開する | `fdl publish -m "..."` | `.fdl/` にコミットを固定し、公開先へ push してバージョンの一覧を更新 |

公開前に差分を確認したい場合や、データとメタデータを分けて公開したい場合は、単独の `fdl commit` と `fdl push` を先に実行します。

[はじめての公開](/ja/getting-started)では、この流れをローカルのフォルダで実行します。

## データセットのディレクトリ

空のフォルダに[サンプルの CSV](/ja/getting-started#データセットを作る) を `sales.csv` として保存します。

```sh
fdl init --name shop
```

`fdl init` は `datapackage.json`・`README.md`・`.gitignore` を書きます。このディレクトリをバージョン管理に入れてください。

`datapackage.json` はデータセットのソースです。名前、変わらない ID（`id`）、テーブル、公開先を持ちます。`id` は変更しないでください。データセットの ID とテーブルの修飾名から、各 Iceberg テーブルの UUID が決まります。`id` が無いと `fdl commit` は止まります。データセットの名前を変えても UUID は変わりません。

`.fdl/` は、このディレクトリで作ったコミットを持ちます。`.gitignore` が、これをバージョン管理の対象から外します。

## テーブル

`fdl table add FILE` は、CSV・JSON・Parquet のファイルをテーブルとして取り込み、テーブルの名前と列を表示します。名前や型を指定せずに取り込めます。テーブルの名前はファイルの名前、スキーマは `main` になり、列の型は値から決まります。自分で決めるときは、名前と型を渡します。

```sh
fdl table add sales.csv --name main.sales --type store=string --type amount=number
```

- `--name` には `TABLE` か `SCHEMA.TABLE` を渡します。たとえば `shop.sales` を指定すると、テーブルは `shop` スキーマに入ります。公開する前に決めてください。名前を変えると、読む人には別のテーブルになります
- `--type` には、`string`・`integer`・`number`・`boolean`・`date`・`datetime`・`time` か、`decimal(10,2)` のような DuckDB の型を渡します
- CSV の列に `01100` のような 0 で始まる数字があると、文字列にします。文字列の列は、テーブルを取り込み直しても文字列のままです

UTF-8 でない文字のファイルは、`--encoding shift_jis` のように文字コードを渡します。

`fdl table remove TABLE` は、テーブルを次のコミットから外します。Parquet ファイルは `tables/` に残り、公開済みのバージョンにもテーブルは残ります。

スキーマとテーブルの名前は `[a-z_][a-z0-9_]*` に一致する必要があります。列は、大文字や日本語を含め、ソースの名前のままです。

DuckLake のテーブルは[カタログから直接コミットできます](/ja/guides/publishing#ducklake-カタログの続きをビルドする)。dbt でテーブルを作る場合は、[dbt のモデルを公開する](/ja/guides/dbt)を見てください。

## 公開先

公開先は、データセットを公開する場所です。それぞれ、読み取り用の URL と書き込めるストアを持ちます。`fdl host add` が、`datapackage.json` の `fdl:publish` の下に書きます。

```sh
fdl host add site --name local
```

2 つ目の公開先は任意です。S3 を使う場合は、バケット、プレフィックス、読み取り用の URL を自分のものに置き換えます。

```sh
fdl host add s3://example-bucket/samples/shop/ --url https://data.example.org/samples/shop/ --name remote
```

両方を追加すると、`datapackage.json` の該当部分は次のようになります。

```json
"fdl:publish": {
  "local": { "url": "http://localhost:8000/", "store": "site" },
  "remote": {
    "url": "https://data.example.org/samples/shop/",
    "store": "s3://example-bucket/samples/shop/"
  }
}
```

- `--url` を付けずに追加したフォルダの `url` は `http://localhost:8000/` になります。自分のコンピューターで `fdl serve` を使って読むためのものです
- `url` は、読む人がファイルを取得する場所です。Iceberg メタデータに書き込まれるので、ストアはこの URL そのものから、HTTP の GET と Range リクエストで配信する必要があります
- `store` は、FDL が書き込む場所です。相対パスのフォルダは、データセットのディレクトリから解決します
- データセットごとに別のプレフィックスを使ってください
- `fdl host add` で `--name` を省くと、公開先の名前は `default` になります
- `--to` で公開先を選びます。指定しないときは、公開先が 1 つならそれを、複数なら `default` という名前のものを使います

公開のデータセットは GitHub Pages でも公開できます。[GitHub Pages で公開する](/ja/guides/github-pages)を見てください。

### 静的カタログサイトとメタデータの出力

FDL コアは、機械可読な FDL 目録と Iceberg v3 メタデータを公開することに責務を絞り、ルート直下に人向けの `index.html` は生成しません。静的サイトジェネレーターやカタログ画面に渡す正規化済みメタデータと文書一式を出力するには、`fdl export --out-dir DIR`（データファイルが無い段階では `fdl export --meta-only`）を使います。

### S3 互換ストレージ

先にバケットを作ります。認証情報は環境変数で渡し、`datapackage.json` には書かないでください。

| 変数 | 値 |
| --- | --- |
| `AWS_ACCESS_KEY_ID`・`AWS_SECRET_ACCESS_KEY` | 認証情報 |
| `AWS_SESSION_TOKEN` | 一時的な認証情報の場合 |
| `AWS_PROFILE` | 上の変数を設定しないときに使う、AWS の設定ファイルのプロファイル |
| `AWS_REGION` | リージョン。Cloudflare R2 では `auto` |
| `AWS_ENDPOINT_URL` | Amazon S3 では設定しません。ほかのプロバイダーでは、バケットとプレフィックスを含めない S3 API のエンドポイント（`https://<account-id>.r2.cloudflarestorage.com` など） |

環境変数のキーは、コマンドが終わるまで変わりません。長い push の途中で一時的な認証情報の期限が切れる場合は、`AWS_ACCESS_KEY_ID` を設定せず、新しい認証情報を出力するコマンドを `~/.aws/config` に書きます。FDL は期限の前にこのコマンドを実行し直します。

```ini
[default]
credential_process = /path/to/print-credentials
```

コマンドは、AWS CLI の場合と同じく `Version`（`1`）、`AccessKeyId`、`SecretAccessKey`、`SessionToken`、`Expiration` を含む JSON を出力します。

ストアは条件付き PUT に対応している必要があります。ストアが条件付きの書き込みを未対応として拒否すると、FDL は止まります。`fdl push` と `fdl publish` には、データセットのプレフィックスに対する読み取りと書き込みの権限が必要です。Amazon S3 では一覧の権限も必要です。無いと、存在しないファイルに 404 ではなく 403 を返すためです。`fdl repair` には一覧の権限、`fdl expire` には一覧と削除の権限が必要です。

## 公開する

環境変数 `FDL_AUTHOR_NAME` か Git の `user.name` に、公開する作者名を設定してください。

```sh
fdl publish --to local -m "Add the December sales"
```

`fdl publish` は、公開先の最新バージョンの続きとしてソースからコミットを作り、データ・Iceberg v3 メタデータ・コミットの目録を公開先へコピーし、次の SemVer バージョンを付けて `datapackage.json` を更新します。最新バージョンから変更が無いときは `nothing to publish` と表示し、終了コード 0 で終えます。

メッセージは省略でき、`-m` を繰り返すと段落を追加できます。作者名は `FDL_AUTHOR_NAME`、無ければ Git の `user.name` を使います。コミットの目録は公開されるので Git の `user.email` はコピーしません（アドレスを含めるには `FDL_AUTHOR_EMAIL` を設定します）。

コミットを作る際に次の検査も行います。

- すべてのデータファイルの SHA-256 を記録します。ファイルが作者の公開したものと同じかを、誰でも確認できます
- 宣言した主キーをデータと照合し、キーが重複するか、空の列があると止まります
- テーブルの行数が前のコミットの半分より少ない場合と、値のあった列が全行で空になった場合に警告します
- 表示するテーブルごとに、行数、列の統計、先頭の最大 10 行をまとめた[プロファイル](/ja/guides/reading#プロファイル)を作ります

`fdl publish` が push も行う場合は、両方の処理が終わるまで同じ書き込みロックを保持します。push 中に読み戻して検証したメタデータと、既存ファイルのサイズが一致した結果を公開前の最初の確認に利用します。新たに送信したデータとプロファイルは改めて確認します。公開を別のコマンドで実行した場合や、バージョン一覧の更新が競合して再試行する場合は、ファイルを改めて確認します。

コミットの後に push や公開に失敗しても、コミットは手元に残り、エラーにそのコミット ID が表示されます。もう一度 `fdl publish` を実行すると、同じコミット ID のまま公開を続けます。

書き込み中に SIGINT または SIGTERM（Windows では Ctrl+C または Ctrl+Break）を受けると、FDL は新規の書き込みを止め、処理中の書き込みが終わるのを待ってからロックを解放し、エラー終了します。完了した書き込みは残ります。強制終了や通信障害で解放できなかった場合は、次の手順で復旧します。

ローカルのストアでは、書き込みを始めるとルートに `.fdl-publish.lock` を作ります。強制終了でファイルが残った場合は、書き込みが停止したことを確認してから削除してください。

S3 の場合は `fdl unlock --to HOST` でロックを確認します。所有者の UUID、取得時刻、実行元が表示されます。実行元にはプロセス ID と、`FDL_WRITER_ID`、`GITHUB_RUN_ID`、OS 名の順で最初に使える値を記録します。公開先から読める情報なので、`FDL_WRITER_ID` には公開できるジョブ名などを指定してください。

表示されたプロセスまたはジョブが終了し、書き込みが残っていないことを確認できた場合だけ、`fdl unlock --to HOST --stopped-owner UUID` を実行してください。所有者が違う場合や、30 秒の確認中にロックの更新があった場合は解放しません。通信障害や一時停止でも更新が途絶えるため、時刻だけで停止を判断しないでください。復旧に必要な操作はロックの読み取りと条件付き PUT です。一覧の取得や削除は行いません。

同じコミットを S3 の公開先にも公開する場合は、次のコマンドを実行します。

```sh
fdl publish --to remote
```

## 公開前に確認する・分けて公開する（`commit` と `push`）

公開前に差分や警告を人が確認したい場合や、データとメタデータを分けて公開したい場合は、単独の `fdl commit` と `fdl push` を使います。

```sh
id=$(fdl commit --to local -m "Add the December sales")
fdl diff --to local latest "$id"
fdl push --to local "$id"
fdl publish --to local "$id"
```

- `fdl commit` はテーブルと説明を固定してコミット ID を出力します（変更が無ければ `nothing to commit`）。`.fdl/` の無い新しいチェックアウトでは `--to HOST` を指定して公開先の最新バージョンの続きにします
- `fdl push` はデータ・Iceberg v3 メタデータ・コミットの目録を公開先へコピーします。バージョン番号はまだ付かないため、最新のバージョンを読む人には見えません
- `fdl publish` を `-m`・`--data-only`・`--meta-only`・`COMMIT` 無しで実行すると、手元の最後のコミット（`fdl commit` や `fdl restore` で作ったもの）が公開先の一覧に無ければそのコミットを公開します。ソースに未コミットの変更がある場合は標準エラーに警告します
- データと説明を分けて公開するときは、`--data-only` または `--meta-only` を `fdl publish` でも `fdl commit` でも使えます

### データだけ、または説明だけをコミットする

データを定期的に更新するジョブに `--data-only` を指定すると、別の場所で編集した説明を引き継げます。説明を編集するときは、手元にデータファイルがなくても `--meta-only` でコミットできます。

どちらか一方を選びます。変更する部分はデータセットのディレクトリから、もう一方は公開先の最新のバージョンから取得します。

```sh
fdl commit --to local --data-only
fdl commit --to local --meta-only
```

どちらも公開済みのバージョンが必要なので、最初のコミットはオプション無しで作ります。コミットの後に公開先の最新のバージョンが変わっていると、`fdl publish` はそのコミットを拒否します。コミットを作り直してください。

## データセットを説明する

キー・メトリクス・内蔵ライセンス・単体エクスポート（`fdl export`）を含む詳しい手順は[メタデータとカタログの作成](/ja/guides/metadata)を、各ファイルに書ける項目のスキーマ URL は[説明ファイルの JSON Schema](/ja/reference/descriptions)を参照してください。

`datapackage.json` に題名と説明を追加します。

```json
{
  "language": "en",
  "title": { "en": "Shop", "ja": "店舗" },
  "description": "Orders and sales"
}
```

文字列だけの値は、データセットの `language` の言語として読みます。オブジェクトは、BCP 47 の言語タグごとの翻訳です。

テーブルは、データセットのディレクトリの中の任意の場所に、テーブルごとのファイルで説明します。列 `amount` を持つテーブル `main.sales` では、`docs/sales.fdl.md` を作ります。

```markdown
---
$schema: https://fdl.queria.io/schemas/v2/table.json
table: main.sales
title: Sales
columns:
  - name: amount
    description: Total price including tax
---
Each row represents one sale.
```

Markdown の本文が、そのテーブルのガイドです。ガイドの無い説明は、YAML だけを `*.fdl.yml` のファイルに書きます。スキーマも同じ形で、`table:` の代わりに `schema: main` と書きます。

```sh
fdl check
```

`fdl check` は、重複した定義、存在しないテーブルと列、不正な値を報告したうえで、読む人に届く文書、テーブル、ガイド、キーを一覧にします。エラーがあるとコミットは止まります。警告では止まりません。このコマンドは何も変更しません。

説明の無いテーブルも、既定では一覧に表示されます。一覧から外すには、`datapackage.json` に `"fdl:undescribed": "hidden"` を追加します。非表示のテーブルにも問い合わせはできます。

### ライセンス

ほかの人がどのライセンスでデータを使えるかを、`datapackage.json` かテーブルの説明に書きます。

```json
{ "licenses": ["CC-BY-4.0"] }
```

[SPDX の識別子](https://spdx.org/licenses/)で書きます。それ以外の利用条件は、自分で決めた `id` と、条件のページの `url` を持つオブジェクトで書きます（`{ "id": "city-terms", "url": "https://example.org/terms" }`）。テーブルの説明に書いたライセンスは、そのテーブルではデータセットのライセンスの代わりになります。

ライセンスの無いテーブルがあると、`fdl check` と `fdl commit` が警告します。非表示のテーブルは対象外です。ライセンスが無いと、ほかの人はデータを使ってよいか判断できません。

### 識別子

次の例では、以下の内容を `companies.csv` に保存して取り込みます。

```csv
company_id,name,parent_id
C000001,North,
C000002,South,C000001
```

```sh
fdl table add companies.csv
```

列の `entity` は、値が何を識別するかを表す名前です。`entity` が同じ列は、別のデータセットの列とも結合できます。独自の識別子は `datapackage.json` で定義します。

```json
{
  "entities": [
    {
      "name": "example.company",
      "title": "Company",
      "pattern": "C[0-9]{6}",
      "register": { "table": "main.companies", "column": "company_id", "label": "name" }
    }
  ]
}
```

必須の項目は `name` だけです。組織の名前など、自分の名前で始めてください。`register` は識別子の一覧を持つテーブルで、`label` はそれぞれの名前が入った列です。`register` の `column` に書く列には、この `entity` が必要です。`pattern` は、値の全体が一致する正規表現です。FDL はデータと照合しません。

市区町村コードの共通の一覧など、ほかのデータセットで定義した識別子を使うときは、[そのデータセットの定義を参照します](/ja/guides/upstreams#ほかのデータセットの識別子定義を使う)。その識別子の一覧を持つテーブルが自分のデータセットにある場合は、ここに `name` と `register` だけを書きます。説明は参照先のデータセットのものを使います。

自分のデータセットにも `fdl:definitions` のデータセットにも定義が無い識別子は、`fdl check` が一覧で表示します。定義が無くてもコミットできます。

### 列の役割

`role` は、列の値が何かを表します。役割は 1 列に 1 つです。自由記述や URL のように、どれにも当てはまらない列には書きません。

| `role` | 値 | 一緒に書く項目 |
| --- | --- | --- |
| `entity` | 識別子、またはその名前 | `entity`（必須）。値が名前なら `form: name` |
| `time` | 年、日付、時刻 | `granularity`。`year`・`month`・`day` など |
| `category` | 業種など、限られた種類の値 | |
| `measure` | 数量 | `unit` と `aggregate`。`aggregate` は `sum`・`average`・`min`・`max` のどれかで、行をまとめられない値は `none` |

```yaml
table: main.sales
columns:
  - { name: city_code, role: entity, entity: example.city }
  - { name: city_name, role: entity, entity: example.city, form: name }
  - { name: year, role: time, granularity: year }
  - { name: industry, role: category }
  - { name: sales, role: measure, unit: JPY, aggregate: sum }
```

`entity: example.city` のように、上の項目から役割が決まる場合は `role` を省略できます。1 つの列に別々の役割の項目があると、`fdl check` がエラーにします。`form: name` の列の値は識別子ではないので、結合には使わないでください。

`unit` は `{ en: people, ja: 人 }` のように、言語ごとに書けます。比率など、複数の列を使う計算は `metrics` に書きます。

### 列どうしの関係

`relations` は、同じテーブルにある、`entity` を持つ 2 つの列の関係を表します。

次の内容を `docs/companies.fdl.yml` に保存して、両方の列に識別子を設定します。

```yaml
table: main.companies
columns:
  - { name: company_id, entity: example.company }
  - { name: parent_id, entity: example.company }
relations:
  - { subject: company_id, property: parentOrganization, object: parent_id }
```

両方の列に値がある行では、`company_id` の会社の親組織が `parent_id` の会社です。

`subject` と `object` には、同じテーブルの列を 1 つずつ書きます。どちらの列にも `entity` が必要です。FDL は `property` の名前を一覧と照合しません。[schema.org](https://schema.org/) など、公開された語彙の名前を使ってください。

### 範囲

データが対象とする場所と期間を、`datapackage.json` かテーブルの説明に書きます。

```json
{
  "spatial_coverage": ["JP"],
  "temporal_coverage": { "start": "2020-04", "end": null }
}
```

`spatial_coverage` はコードのリストです。

- 国は ISO 3166-1 alpha-2 のコードで書きます（`JP`）
- 国の行政区画は ISO 3166-2 のコードで書きます（`JP-13`）
- 日本の地方公共団体は 6 桁のコードで書きます（`131016`）
- 地理上の地域は UN M49 のコードで書きます（世界は `001`、ヨーロッパは `150`）
- 欧州連合は `EU` と書きます

これらのどれでもない集まりは、含まれる国を並べます。`temporal_coverage` には、年、月、日のいずれかを書きます。データの更新が続いている間は、`end` を空にします。

### 文書

FDL は、次のファイルをデータと一緒に、コミットの目録の resource として配ります。

- データセットのディレクトリの `README.md`（データセットのガイド）
- `*.fdl.md` のファイルの Markdown の本文
- これらのガイドの翻訳
- データセット・スキーマ・テーブルの `documents` に書いたファイルと、データセットの `image`
- これらの Markdown がリンクする、データセットのディレクトリの中のファイル

`fdl check` は、次のコミットが配る文書をすべて表示します。公開する前に一覧を確認してください。FDL は文書を元のまま配ります。データセットの Markdown・HTML・SVG を表示するページを自分で作るときは、サニタイズする必要があります。

### ガイドの翻訳

ガイドは、データセットの `language` の言語で書きます。翻訳するには、ガイドの隣に、`.md` の前に BCP 47 の言語タグを入れた名前のファイルを置きます。

```
README.md              データセットのガイド
README.ja.md           その日本語訳
docs/sales.fdl.md      main.sales の説明。本文がガイドです
docs/sales.fdl.ja.md   そのガイドの日本語訳
```

言語タグは 2 文字の言語で始まるものに限ります。`README.old.md` は翻訳として扱いません。`*.fdl.md` の翻訳のファイルには、ガイドの本文だけを書きます。フロントマターは書きません。Git が無視している翻訳は、警告を出して配布しません。

翻訳は任意です。翻訳が無い言語では、読む側は元のガイドを表示します。

```sh
fdl check
```

```
document README.ja.md (ja of README.md)
document README.md
document docs/sales.fdl.ja.md (ja of docs/sales.fdl.md)
document docs/sales.fdl.md
descriptions checked
```

### dbt の説明

dbt から説明を取り込むには、`datapackage.json` に `"fdl:dbt": {"manifest": "target/manifest.json"}` を追加し、`fdl check` の前に manifest を生成します。FDL は、スキーマとエイリアスでモデルを対応させ、モデルと列の説明、主キーを取り込みます。`*.fdl.yml` のファイルが dbt のモデルのパスの下にある場合は、`.dbtignore` に `*.fdl.yml` を追加してください。

## DuckLake カタログの続きをビルドする

この例には別のデータセットを使います。新しい空のフォルダから始めます。バケット、プレフィックス、URL を自分のものに置き換えます。

```sh
fdl init --name orders
fdl host add s3://example-bucket/samples/orders/ --url https://data.example.org/samples/orders/ --name remote
```

[DuckLake](https://ducklake.select/) で作ったデータセットは、そのままコミットできます。`datapackage.json` の `fdl:ducklake` にカタログのデータベースと、DuckLake のデータパスの公開先での場所を書きます。

```json
"fdl:ducklake": { "catalog": "metadata.db", "path": "tables/" }
```

`fdl commit` はカタログの最新のスナップショットを読み、DuckLake のテーブルごとに `<schema>.<table>` という名前のテーブルを作ります。データファイルは DuckLake が書いた場所のまま参照するので、公開先かデータセットのディレクトリに、すでにある必要があります。

- `DATA_INLINING_ROW_LIMIT 0` で書いてください。行や削除をカタログの中に持つテーブルは拒否します
- 64 ビットより広い整数と `UBIGINT` には、対応する Iceberg の型がありません。`BIGINT` か `DECIMAL` にキャストしてください
- 既定値を付けて列を追加したテーブルは拒否します。その列を含めてテーブルを作り直してください
- パーティションのあるテーブルは、パーティションの無い Iceberg テーブルとして書きます

バケット用の S3 シークレットを設定した DuckDB で次の SQL を実行します。DuckDB がデータファイルを公開先に書き込みます。コミットする前に DuckDB を終了します。

```sql
ATTACH 'ducklake:metadata.db' AS lake
  (DATA_PATH 's3://example-bucket/samples/orders/tables/', DATA_INLINING_ROW_LIMIT 0);
CREATE TABLE lake.main.orders AS SELECT 1 AS id;
```

```sh
fdl publish --to remote
```

### 公開済みのバージョンの続きをビルドする

一部の行だけを追加または置き換えるビルドには、前のビルドが残した DuckLake カタログが必要です。各コミットはカタログのコピーを公開先に保存できます。コピーは、ビューとマクロの SQL を含め、データと同じ範囲に公開されます。

`fdl ducklake fetch` は、コピーを `fdl:ducklake` が指すカタログの場所に置くので、CI などの新しいチェックアウトから続きを書けます。この例では `datapackage.json` と `README.md` を別の空のフォルダにコピーし、そこで次のコマンドを実行します。

```sh
fdl ducklake fetch --to remote
```

`fdl ducklake fetch` は、指定が無ければ最新のバージョンを取得します。すでにあるカタログは上書きしません。まだ何も公開されていない場合は、そのことを表示して成功します。

データファイルは公開先に残り、ビルドは新しいファイルを公開先に直接書けます。DuckDB は自身の認証情報でファイルを読み書きします。DuckDB で S3 シークレットをもう一度設定します。公開先のデータパスの URL を指定して、取得したカタログを ATTACH し、行を追加します。

```sql
ATTACH 'ducklake:metadata.db' AS lake
  (DATA_PATH 's3://example-bucket/samples/orders/tables/', OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0);
INSERT INTO lake.main.orders VALUES (2);
```

DuckDB を終了し、更新を公開します。

```sh
fdl publish --to remote
```

### コミット中にリモートファイルを再利用する

S3 にある DuckLake の初回コミットでは、データファイルと削除ファイルをすべて保存できる、本人だけが読める既存のディレクトリを `FDL_SCAN_TEMP_DIR` に指定できます。FDL は SHA-256 の計算中にファイルを一時保存し、キー検査とプロファイル生成で再利用します。正常終了時とエラー時に一時ファイルを削除します。強制終了時には残ることがあります。

未指定の場合、ローカルファイルやハッシュが既知のファイルが混在する場合、事前確認で空き容量が足りない場合は、元の保存先から読み取ります。DuckDB などが使う分の空き容量も確保してください。

### キー検査とプロファイル生成のメモリを調整する

`FDL_SCAN_MEMORY_MIB=4096` を指定すると、読み取り接続ごとに DuckDB のメモリを 4096 MiB、スレッド数を最大 4 に設定します。値には 128 以上の整数を MiB 単位で指定します。未指定時は DuckDB の既定値を使います。小さい値を指定すると検査に時間がかかり、一時ディスクを使う場合があります。制限の対象は DuckDB のバッファで、プロセス全体の使用量は上限を超える場合があります。キーの検査は全件を対象にします。

## S3 で長い公開履歴を確認する

既定では公開、取り下げ、期限切れの記録を HEAD で個別に確認します。`fdl push` や `fdl publish` で `FDL_LIST_RELEASES=1` を指定すると、確認対象が16件を超えたときに、データセットの `releases/` 以下を ListObjectsV2 で取得します。検査のたびに一覧を取得し、個別確認と同じキーを照合します。

最新のキーをすべて取得できる場合だけ有効にしてください。一覧の取得に成功しても、内容が古かったり権限によって一部が表示されなかったりすると、履歴の欠落を見逃すおそれがあります。一覧の取得を拒否された場合やページの取得に失敗した場合は、個別確認に戻ります。一覧の取得は HEAD よりも転送量が増える場合があります。

## S3 で公開対象のメタデータをまとめて確認する

`fdl publish` は既定では各ファイルを個別に確認します。`FDL_LIST_CATALOG=1` を指定すると、存在確認が2件以上残っている範囲ごとに ListObjectsV2 を使います。対象は `catalog/<commit>/`、`rest/<commit>/v1/`、`rest/v1/<commit>/` の3か所だけです。データやプロファイルのサイズは引き続き個別に確認します。`FDL_LIST_RELEASES` とは独立した設定です。

最新の状態を返すストレージでのみ有効にしてください。削除したキーが一覧に残ると、欠落を見逃すおそれがあります。一覧取得の拒否、ページの不整合、必要なキーの不足があれば、その範囲を個別に確認します。要求数を減らせても、応答の転送量や料金が増える場合があります。

## S3 の送信時にメタデータを検証する

既定では `fdl push` は Iceberg ファイルとコミットを指定した REST の表を読み戻して解析します。`fdl publish` が push も行う場合も同様です。条件付きで新規作成したオブジェクトの SHA-256 を検証し、正しい値を返すストレージでは、`FDL_VERIFY_CATALOG_PUT=1` を指定できます。応答の SHA-256 が一致すると、同じバイト列を手元で解析して GET を省きます。保存後に読み取れることも確認したい場合は既定のまま使ってください。

削除ファイルや空間列のある表は対象外です。既存オブジェクト、応答に全体のチェックサムがない場合、1回の push で保持する合計 8 MiB の枠を超える分は読み戻します。チェックサム指定が未対応の場合は条件付き PUT を通常の形式で再試行します。全体の SHA-256 が異なる場合は処理を中止します。データやプロファイルの検査は変わりません。この設定には一覧の権限は不要です。

## ローカルファイルの再確認

既定では、コミットの準備時に `fdl table add` で取り込んだファイルを読み直し、ハッシュを計算します。変更時刻を正確に記録する POSIX ファイルシステムでビルドを繰り返す場合は、`FDL_TRUST_FILE_STAT=1` を指定できます。ファイルと手元の `.fdl/` を自分で管理し、ビルド中に他のプロセスが書き込まない環境で使ってください。

FDL は通常ファイルのハッシュを計算したときに、デバイス番号、inode 番号、サイズ、更新時刻、状態変更時刻を `.fdl/file-stat.json` に記録します。次回からは、単一ファイルの表で、パス、期待するハッシュ、列定義と5つの記録が一致すると、ローカルの親コミットのハッシュと統計を再利用します。記録がない場合、属性が変わった場合、シンボリックリンクの場合はファイルを読みます。初回は全件を読む場合があります。設定を解除すると内容を再確認できます。

属性だけでは内容の一致を証明できません。時刻の精度が低い場合や、ファイルシステムの復元や記録の改ざんがあった場合、変更を見逃すおそれがあります。共有ストレージや信頼できない作業環境での利用、独立した検証には既定の設定を使ってください。DuckLake は既に不変のファイルパスに対してハッシュを再利用しており、この設定には依存しません。
