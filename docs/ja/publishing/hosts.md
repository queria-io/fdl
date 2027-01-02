---
title: フォルダやストレージに公開する
description: fdl init から fdl publish までの各手順、S3 互換ストレージの公開先、テーブルと列の説明。
---

公開先の `datapackage.json` の全行に `fdl:version` がある場合は、[既存の公開履歴を移行する手順](/ja/publishing/migrating-release-history)を先に確認してください。

公開は、データセットのディレクトリで行う 3 つの手順です。

| 手順 | コマンド | 変更するもの |
| --- | --- | --- |
| データセットを作る | `fdl init` | データセットのディレクトリ |
| ファイルやテーブルを追加する | `resources` にファイルを指定する、`fdl add` を実行する、または DuckLake でビルドする | データセットのディレクトリ |
| バージョンを公開する | `fdl publish -m "..."` | `.fdl/` にコミットを固定し、公開先へ push してバージョンの一覧を更新 |

公開前に差分を確認したい場合や、データとメタデータを分けて公開したい場合は、単独の `fdl commit` と `fdl push` を先に実行します。

[クイックスタート](/ja/introduction/quick-start)では、この流れをローカルのフォルダで実行します。

## データセットのディレクトリ

空のフォルダに[サンプルの CSV](/ja/introduction/quick-start) を `sales.csv` として保存します。

```sh
fdl init --name shop
fdl add sales.csv
```

`fdl init` は `datapackage.json`・`README.md`・`.gitignore` を書きます。このディレクトリをバージョン管理に入れてください。

`datapackage.json` はデータセットのソースです。名前、変わらない ID（`id`）、説明を持ちます。`id` は変更しないでください。データセットの ID とテーブルの修飾名から、各 Iceberg テーブルの UUID が決まります。`id` が無いと `fdl commit` は止まります。データセットの名前を変えても UUID は変わりません。

`.fdl/` は、このディレクトリで作ったコミットを持ちます。`.gitignore` が、これをバージョン管理の対象から外します。

表を追加するには[ファイルの取り込み](/ja/creating/import)、ファイルをそのまま配るには[リソース](/ja/creating/resources)を参照してください。外部ツールで表を作る場合は[ビルド手順](/ja/creating/ducklake)を使います。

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

公開のデータセットは GitHub Pages でも公開できます。[GitHub Pages で公開する](/ja/publishing/github-pages)を見てください。

### 静的カタログサイトとメタデータの出力

FDL コアは、機械可読な FDL 目録と Iceberg v3 メタデータを公開することに責務を絞り、ルート直下に人向けの `index.html` は生成しません。静的サイトジェネレーターやカタログ画面に渡す正規化済みメタデータと文書一式を出力するには、`fdl export --out-dir DIR`（データファイルが無い段階では `fdl export --meta-only`）を使います。

### ゲートウェイ経由で公開する

Queria で書き込み権限があるデータセットに公開できます。秘密情報の管理ツールで `FDL_TOKEN` を渡すか、公開先に対応する[認証コマンド](/ja/spec/credentials)を設定してください。`acme/shop` は自分のアカウント名とデータセット名に置き換えます。

```sh
fdl host add --gateway acme/shop
fdl publish -m "売上を追加"
```

既定のレジストリでは、読み書きに同じ URL `https://data.queria.io/datasets/acme/shop/` を使います。書き込みにはパス形式の S3 リクエストを使い、トークンを `x-amz-security-token` で渡します。同じ方式の別のレジストリを使う場合は `FDL_REGISTRY` を設定するか、ゲートウェイの URL を指定してください。書き込みで `FDL_TOKEN` を送るのは選択したレジストリの配下だけです。それ以外の URL には `credentials.toml` の該当する節に `token` または `credential_process` を設定します。ゲートウェイは DuckLake から直接読める AWS 認証情報を発行しないので、ビルドするファイルは手元に置いてください。

公開が途中で止まった場合、原因を解消してから、表示されたコミット ID と同じ公開先・バージョン指定で `fdl publish COMMIT_ID` を実行してください。予約内容が一致すれば、オブジェクトの一覧を取得せずに公開を再開できます。すでに最新版なら、現在の ETag を条件に同じバージョン一覧を送って登録をやり直します。どちらも新たな版を増やしません。一覧取得や削除の権限がないゲートウェイでは、一覧全体の再構築や旧版の失効はできません。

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
