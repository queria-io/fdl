---
title: 公開する
description: fdl init から fdl publish までの各手順、S3 互換ストレージの公開先、テーブルと列の説明。
---

公開は、データセットのディレクトリで行う 3 つの手順です。

| 手順 | コマンド | 変更するもの |
| --- | --- | --- |
| データセットを作る | `fdl init` | データセットのディレクトリ |
| ファイルやテーブルを追加する | `resources` にファイルを指定する、`fdl table add` を実行する、または DuckLake でビルドする | データセットのディレクトリ |
| バージョンを公開する | `fdl publish -m "..."` | `.fdl/` にコミットを固定し、公開先へ push してバージョンの一覧を更新 |

公開前に差分を確認したい場合や、データとメタデータを分けて公開したい場合は、単独の `fdl commit` と `fdl push` を先に実行します。

[はじめての公開](/ja/getting-started)では、この流れをローカルのフォルダで実行します。

## 変更のない表を共有する（試験中）

すべての読み手と失効処理が[共有先の解決](/ja/spec/layout)に対応する配信先に限り、`FDL_SHARE_ICEBERG=1 fdl push` または `FDL_SHARE_ICEBERG=1 fdl publish -m "update"` を使えます。既定ではコミットごとに生成します。設定を解除しても過去の共有先は変わりません。

最新の公開と表名、スキーマ、列 ID、Iceberg のコメント、ファイルと統計が一致する場合に共有します。ハッシュがないファイル、空間列や削除ベクトルを持つ表は対象外です。作成元が失効しても、参照が残る限り表を読めます。共有ファイルの破損は参照元すべてに影響します。元のファイルを復旧してください。

## データセットのディレクトリ

空のフォルダに[サンプルの CSV](/ja/getting-started#データセットを作る) を `sales.csv` として保存します。

```sh
fdl init --name shop
```

`fdl init` は `datapackage.json`・`README.md`・`.gitignore` を書きます。このディレクトリをバージョン管理に入れてください。

`datapackage.json` はデータセットのソースです。名前、変わらない ID（`id`）、説明を持ちます。`id` は変更しないでください。データセットの ID とテーブルの修飾名から、各 Iceberg テーブルの UUID が決まります。`id` が無いと `fdl commit` は止まります。データセットの名前を変えても UUID は変わりません。

`.fdl/` は、このディレクトリで作ったコミットを持ちます。`.gitignore` が、これをバージョン管理の対象から外します。

## 名前付きファイル

[ほかのデータセット](/ja/guides/upstreams)を使う分析モデルは、テーブルを作らずに依存先のバージョンを固定して公開できます。モデルを `semantic/financials.ossie.yml` に保存し、`fdl init` が作った `datapackage.json` に次の項目を追加します。データセットの `id`、`name`、`dependencies` は残してください。

```json
{
  "resources": [
    { "name": "financials", "path": "semantic/financials.ossie.yml" }
  ]
}
```

- `name` にはパッケージ内で一意の名前を `[a-z0-9_][a-z0-9_.-]*` の形式で指定します。ファイルを移動して `path` を書き換えても、利用者は引き続き `financials` で参照できます。
- `path` にはデータセットのディレクトリからの相対パスを 1 つ指定します。同じファイルの宣言は `resources` か `documents` のいずれか一方に書いてください。`tables/` 配下、隠しファイルや隠しディレクトリ、シンボリックリンク、ルートの `README.md`・`datapackage.json`・`fdl-lock.json` は指定できません。
- `title`、`description`、`format`、`mediatype` を指定するときは、空でない文字列にします。FDL はファイルをそのまま保存します。内容の検証にはモデルに対応したツールを使ってください。

依存先と公開先を設定したら、通常の手順で公開します。

```sh
fdl lock
fdl check
fdl commit -m "Add the financial model"
fdl push
fdl publish
```

ルートの `README.md` からは `[モデル](semantic/financials.ossie.yml)` のような相対パスでリンクできます。明示したファイルは Git の管理対象外でも配布されます。[コミットの目録](/ja/spec/layout#名前付きファイルのリソース)には、ファイルの元の相対パスも記録されます。公開前にファイルの内容とパスの両方を確認してください。`fdl diff` で名前ごとに変更を確認できます。

内容・論理名・公開メタデータが同じなら、手元のパスの変更だけでは新しい版を作りません。名前付きファイルの削除・改名は破壊的変更です。復元には最後にコミットした相対パスを使います。

依存だけのパッケージも公開できます。空でない `dependencies` を宣言し、`fdl lock`、`fdl check` の順に実行します。公開目録の `resources` は空配列にできます。固定先の更新だけでもコミットできます。復元時は配信先に問い合わせず固定した版を戻します。失効処理は依存先のデータを削除しません。

## テーブル

初回の取り込みで DuckLake 拡張を読み込み、`.fdl/metadata.db` に作業カタログ、`tables/` にデータを作ります。取り込みで手元の `datapackage.json` は変わりません。両ディレクトリには未公開の作業内容があるので、公開前に削除しないでください。新しい作業環境では `fdl host add` で公開先を登録し、取り込みの前に `fdl ducklake fetch` で最新の作業カタログと必要なファイルを取得します。外部カタログの設定がある場合はそちらを使います。

再取り込みでは既存の表を更新します。同じ列名は ID を維持し、列の追加・削除に対応します。互換性のない型変更は失敗し、表は元のままです。改名時に ID を維持するには DuckLake で `ALTER TABLE` を実行します。ファイルで列名だけを変えると列の削除と追加として扱います。古いコミットの参照先を保つため、DuckLake 側でファイルを独自に削除しないでください。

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

公開先には読み取り用 URL と書き込み用ストアを指定します。`fdl host add` はこの作業環境の `.fdl/config.json` に保存します。CI でも設定できるよう、コマンドをビルドスクリプトに残してください。

```sh
fdl host add site --name local
```

2 つ目の公開先は任意です。S3 を使う場合は、バケット、プレフィックス、読み取り用の URL を自分のものに置き換えます。

```sh
fdl host add s3://example-bucket/samples/shop/ --url https://data.example.org/samples/shop/ --name remote
```

`fdl config show` で公開先と外部 DuckLake の設定を確認できます。

- `--url` を付けずに追加したフォルダの `url` は `http://localhost:8000/` になります。自分のコンピューターで 静的 HTTP サーバー を使って読むためのものです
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

ストアは条件付き PUT に対応している必要があります。ストアが条件付きの書き込みを未対応として拒否すると、FDL は止まります。`fdl push` と `fdl publish` には、データセットのプレフィックスに対する読み取りと書き込みの権限が必要です。Amazon S3 では一覧の権限も必要です。無いと、存在しないファイルに 404 ではなく 403 を返すためです。`fdl host repair` には一覧の権限、`fdl host expire` には一覧と削除の権限が必要です。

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
- プロファイルの生成は任意です。列統計とサンプル行を含める場合は、新しいコミットを作るときに `fdl commit --profile` または `fdl publish --profile -m "Update"` を使います。公開前にサンプルの内容を確認してください。固定済みのコミットに後から追加することはできません。

`fdl publish` が push も行う場合は、両方の処理が終わるまで同じ書き込みロックを保持します。push 中に読み戻して検証したメタデータと、既存ファイルのサイズが一致した結果を公開前の最初の確認に利用します。新たに送信したデータとプロファイルは改めて確認します。公開を別のコマンドで実行した場合や、バージョン一覧の更新が競合して再試行する場合は、ファイルを改めて確認します。

コミットの後に push や公開に失敗しても、コミットは手元に残り、エラーにそのコミット ID が表示されます。版の予約後に一覧の更新が失敗した場合は、先に `fdl host repair` を実行してください。もう一度 `fdl publish` を実行すると、同じコミット ID のまま公開を続けます。

書き込み中に SIGINT または SIGTERM（Windows では Ctrl+C または Ctrl+Break）を受けると、FDL は新規の書き込みを止め、処理中の書き込みが終わるのを待ってからロックを解放し、エラー終了します。完了した書き込みは残ります。強制終了や通信障害で解放できなかった場合は、次の手順で復旧します。

ローカルのストアでは、書き込みを始めるとルートに `.fdl-publish.lock` を作ります。強制終了でファイルが残った場合は、書き込みが停止したことを確認してから削除してください。

S3 の場合は `fdl host unlock --to HOST` でロックを確認します。所有者の UUID、取得時刻、実行元が表示されます。実行元にはプロセス ID と、`FDL_WRITER_ID`、`GITHUB_RUN_ID`、OS 名の順で最初に使える値を記録します。公開先から読める情報なので、`FDL_WRITER_ID` には公開できるジョブ名などを指定してください。

表示されたプロセスまたはジョブが終了し、書き込みが残っていないことを確認できた場合だけ、`fdl host unlock --to HOST --stopped-owner UUID` を実行してください。所有者が違う場合や、30 秒の確認中にロックの更新があった場合は解放しません。通信障害や一時停止でも更新が途絶えるため、時刻だけで停止を判断しないでください。復旧に必要な操作はロックの読み取りと条件付き PUT です。一覧の取得や削除は行いません。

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

- `fdl commit` はテーブルと説明を固定してコミット ID を出力します（変更が無ければ `nothing to commit`）。新しいチェックアウトでは `fdl host add` で公開先を登録し、 `--to HOST` を指定して公開先の最新バージョンの続きにします
- `fdl push` はデータ・Iceberg v3 メタデータ・コミットの目録を公開先へコピーします。バージョン番号はまだ付かないため、最新のバージョンを読む人には見えません
- 未公開のコミットがある場合、`fdl publish` は作業内容がそのコミットと一致するときだけ再試行します。差分がある場合や検査に失敗した場合は停止します。固定した内容を公開するには `fdl publish COMMIT`、変更を含めるには先に `fdl commit` を実行してください。`-m` は新しく作るコミットの説明だけに使います。
- 部分更新には `fdl commit --data-only` または `fdl commit --meta-only` を使い、`fdl publish COMMIT` で公開します。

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

### ライセンス

ほかの人がどのライセンスでデータを使えるかを、`datapackage.json` かテーブルの説明に書きます。

```json
{ "licenses": ["CC-BY-4.0"] }
```

[SPDX の識別子](https://spdx.org/licenses/)で書きます。それ以外の利用条件は、自分で決めた `id` と、条件のページの `url` を持つオブジェクトで書きます（`{ "id": "city-terms", "url": "https://example.org/terms" }`）。テーブルの説明に書いたライセンスは、そのテーブルではデータセットのライセンスの代わりになります。

ライセンスの無いテーブルがあると、`fdl check` と `fdl commit` が警告します。非表示のテーブルは対象外です。ライセンスが無いと、ほかの人はデータを使ってよいか判断できません。

### 識別子

結合には主キーと外部キーを使います。必要に応じて `rdfType` に意味を示す URI を指定します。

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

## DuckLake カタログの続きをビルドする

この例には別のデータセットを使います。新しい空のフォルダから始めます。バケット、プレフィックス、URL を自分のものに置き換えます。

```sh
fdl init --name orders
fdl host add s3://example-bucket/samples/orders/ --url https://data.example.org/samples/orders/ --name remote
```

既存の [DuckLake](https://ducklake.select/) データセットを使う場合は、外部カタログと、公開先のルートから見たデータの保存場所を指定します。

```sh
fdl config ducklake metadata.db --path tables/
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

新しい作業環境や CI では、カタログの取得前に公開先と外部カタログを設定し直します。この例では `datapackage.json` と `README.md` を別の空のフォルダにコピーし、そこで次のコマンドを実行します。

```sh
fdl host add s3://example-bucket/samples/orders/ --url https://data.example.org/samples/orders/ --name remote
fdl config ducklake metadata.db --path tables/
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

## 変更があるか手元のスナップショットで確認する

通常の `fdl publish` は、変更がなくても最新の表を公開先から読み直します。手元の `.fdl/` を信頼でき、書き込みが重ならない場合は `FDL_REUSE_LOCAL_SNAPSHOT=1 fdl publish -m "update"` でこの読み取りを省けます。

公開一覧、履歴、公開先の記述子とその SHA-256 は毎回検査します。最新の公開が手元の HEAD と同じで、記述子のバイト列が一致し、手元の Iceberg カタログを検証できる場合だけ使います。記述子のハッシュは表のファイル一覧を保証しません。変更がない場合は、公開後に生じた表の欠損や破損を見逃す可能性があります。公開先を再確認するにはこの設定を外してください。

対象は全体の変更判定のみです。新しい公開では書き込みロックの下で公開先を再検証します。コミット ID を指定した場合の確認は省きません。`FDL_LIST_RELEASES` とは独立しています。

## S3 で公開履歴を確認する

既定では公開記録を1件ずつ読み、公開一覧の項目と直前の版番号を照合します。一括公開では同じロックの下で公開一覧が一致した場合だけこの検証結果を再利用します。次の版の候補と失効記録の有無は既定で HEAD を使って個別に確認します。`fdl push` や `fdl publish` で `FDL_LIST_RELEASES=1` を指定すると、公開一覧に1件以上の版があるときに、データセットの `releases/` 以下を ListObjectsV2 で取得します。検査のたびに一覧を取得し、個別確認と同じキーを照合します。

最新のキーをすべて取得できる場合だけ有効にしてください。一覧の取得に成功しても、内容が古かったり権限によって一部が表示されなかったりすると、履歴の欠落を見逃すおそれがあります。一覧の取得を拒否された場合やページの取得に失敗した場合は、個別確認に戻ります。一覧の取得は HEAD よりも転送量が増える場合があります。

### 照合済みの公開記録を再利用する

手元の作業ディレクトリを信頼できる場合は `fdl push` または `fdl publish` に `FDL_LIST_RELEASES=1` と `FDL_CACHE_RELEASES=1` を両方指定できます。初回は各版の記録を読みます。次回以降も `releases/` の一覧を取得し、失効記録の有無を検査します。公開先、パッケージ、直前の版番号、公開一覧の項目全体、引用符付き ETag、バイト数が前回の検証結果と一致する場合だけ本文の取得を省きます。失効した版では失効記録の ETag とバイト数も照合し、削除の進捗を毎回確認します。新しい記録や内容の変更、一覧の取得失敗、ETag やサイズの欠落、キャッシュの読み取り失敗があれば該当する記録を読みます。書き込み競合後の再試行と失効処理ではキャッシュを使いません。

最新の一覧を漏れなく取得でき、本文が変わると ETag も変わるストレージでのみ使ってください。同じ ETag とサイズのまま置き換えられた記録は検知できません。毎回本文を検証するには、どちらかの設定を外します。`.fdl/release-checks-v1.json` を削除しても次回は全件を読みます。一覧の転送量と手元での比較は履歴の件数に比例します。

## S3 で公開対象のメタデータをまとめて確認する

`fdl publish` は既定では各ファイルを個別に確認します。`FDL_LIST_CATALOG=1` を指定すると、存在確認が2件以上残っている範囲ごとに ListObjectsV2 を使います。対象は `catalog/<commit>/`、`rest/<commit>/v1/` の2か所だけです。データやプロファイルのサイズは引き続き個別に確認します。`FDL_LIST_RELEASES` とは独立した設定です。

最新の状態を返すストレージでのみ有効にしてください。削除したキーが一覧に残ると、欠落を見逃すおそれがあります。一覧取得の拒否、ページの不整合、必要なキーの不足があれば、その範囲を個別に確認します。要求数を減らせても、応答の転送量や料金が増える場合があります。

## S3 の送信時にメタデータを検証する

既定では `fdl push` は Iceberg ファイルとコミットを指定した REST の表を読み戻して解析します。`fdl publish` が push も行う場合も同様です。条件付きで新規作成したオブジェクトの SHA-256 を検証し、正しい値を返すストレージでは、`FDL_VERIFY_CATALOG_PUT=1` を指定できます。応答の SHA-256 が一致すると、同じバイト列を手元で解析して GET を省きます。保存後に読み取れることも確認したい場合は既定のまま使ってください。

削除ファイルや空間列のある表は対象外です。既存オブジェクト、応答に全体のチェックサムがない場合、1回の push で保持する合計 8 MiB の枠を超える分は読み戻します。チェックサム指定が未対応の場合は条件付き PUT を通常の形式で再試行します。全体の SHA-256 が異なる場合は処理を中止します。データやプロファイルの検査は変わりません。この設定には一覧の権限は不要です。

一括公開では、REST の名前空間、表一覧、固定版の設定も、チェックサムが一致すれば同じロック内での存在確認を省きます。照合できなかった場合、別コマンドでの公開、競合後の再試行では改めて確認します。
