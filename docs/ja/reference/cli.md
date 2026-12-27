---
title: コマンド
description: fdl CLI のすべてのコマンドと、それぞれが読み書きするもの。
---

コマンドはデータセットのディレクトリ（ソースの `datapackage.json` があるフォルダ）で実行します。スクリプトなど別の場所から実行するときは、`git -C` と同じように、コマンドの前に `-C DIR` を渡します。

公開先を読み書きするコマンドは `--to HOST` を受け取ります。HOST は `fdl:publish` の下の名前です。指定しないときは、公開先が 1 つならそれを、複数なら `default` という名前のものを使います。`fdl log` と `fdl url` は `--from URL` も受け取ります。URL は、認証なしで読めるデータセットの読み取り用 URL です。

## データセットを作る

| コマンド | すること |
| --- | --- |
| `fdl init` | 現在のフォルダに `datapackage.json`・`README.md`・`.gitignore` を作ります |
| `fdl add FILE [--name [SCHEMA.]TABLE] [--type COLUMN=TYPE]... [--encoding ENCODING]` | CSV・JSON・Parquet のファイルをテーブルとして取り込みます。データファイルの名前は中身から決まります。テーブルの名前と列の型は、省くとファイルから決まります。UTF-8 でない文字のファイルは、`--encoding shift_jis` のように文字コードを渡します |
| `fdl remove TABLE` | テーブルを次のコミットから外します。公開済みのバージョンには残ります |
| `fdl check` | 識別子、説明、テーブルの参照を検証し、次のコミットが配る文書を一覧にします |
| `fdl status [--to HOST]` | 最後のコミット、そのコミットが公開先にあるか、まだコミットしていない変更を表示します |
| `fdl preview` | 題名、列の数、説明のある列、ガイドを表示します |

## 公開する

| コマンド | すること |
| --- | --- |
| `fdl host add [STORE] [--url URL] [--name NAME]` | データセットの公開先を追加します。`STORE` は FDL がファイルを書くフォルダか `s3://` のアドレスで、省くと `site` です。`URL` は読む人がファイルを取得する場所で、フォルダでは省くと `http://localhost:8000/` になります。`NAME` は、公開先が複数あるときに `--to` で選ぶための名前です |
| `fdl host list` | 公開先の名前・URL・ストアを一覧にします |
| `fdl commit [--data-only \| --meta-only] [--to HOST] [-m MESSAGE]` | データセットの全体か一部を、変更できないコミットとして固定し、その ID を出力します。前のコミットから変わったところは標準エラーに出します |
| `fdl push [--to HOST] [COMMIT]` | コミットを公開先にコピーし、Iceberg メタデータを書きます |
| `fdl publish [--to HOST] [--minor \| --major] [COMMIT]` | コミットにバージョン番号を付け、最新のバージョンにします。公開先にまだ無いコミットは、先に push します |
| `fdl serve [--to HOST]` | 公開先のフォルダを、その URL で配信します。URL は `http://localhost:8000/` のような、このコンピューターのものに限ります |
| `fdl fetch [--to HOST] [--pushed \| VERSION]` | 公開済みのバージョンか、最後に push したコミットの DuckLake カタログを取得し、その続きをビルドできるようにします |
| `fdl pin` | 上流の各データセットの最新のバージョンを、次のコミットのために記録します |

## バージョンを扱う

| コマンド | すること |
| --- | --- |
| `fdl log [--to HOST \| --from URL]` | 公開済みのバージョンを新しい順に一覧にします |
| `fdl url [--to HOST \| --from URL] [--sql] [VERSION]` | バージョンを読む URL か、DuckDB で読む SQL を出力します |
| `fdl diff [--to HOST] OLD NEW` | 2 つのバージョンの間の変更を表示します |
| `fdl restore [--to HOST] [--data-only] VERSION -m REASON` | 以前のバージョンの内容を、もう一度コミットします |
| `fdl expire [--to HOST] VERSION... [--yes] [--resume]` | 古いバージョンのデータを削除します |
| `fdl withdraw [--to HOST] VERSION... [-m REASON --yes]` | 公開したままにできないバージョンのデータを削除します |
| `fdl repair [--to HOST]` | 失われたか壊れたバージョンの一覧を作り直します |
| `fdl mirror [--per-minute N] URL DESTINATION [VERSION]` | 公開済みのバージョンを自分のストアにコピーします |

`fdl expire` と `fdl withdraw` は、`--yes` を付けるまで、削除するものを表示するだけです。削除は元に戻せません。

## 環境変数

| 変数 | 用途 |
| --- | --- |
| `AWS_ACCESS_KEY_ID`・`AWS_SECRET_ACCESS_KEY`・`AWS_SESSION_TOKEN` | `s3://` のストアの認証情報 |
| `AWS_PROFILE`・`AWS_CONFIG_FILE`・`AWS_SHARED_CREDENTIALS_FILE` | `AWS_ACCESS_KEY_ID` を設定しないときに認証情報を読む AWS の設定 |
| `AWS_REGION` | ストアのリージョン。Cloudflare R2 では `auto` |
| `AWS_ENDPOINT_URL` | Amazon S3 以外のプロバイダーの S3 API のエンドポイント。バケットとプレフィックスは含めません |
| `FDL_AUTHOR_NAME`・`FDL_AUTHOR_EMAIL` | コミットに記録する作者。名前は、指定が無ければ Git の `user.name` を使います。アドレスは、指定したときだけ記録します |
