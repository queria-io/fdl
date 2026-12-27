---
title: コマンド
description: fdl CLI のすべてのコマンドと、それぞれが読み書きするもの。
---

ソースの `datapackage.json` があるディレクトリで実行します。スクリプトなどで別の場所から実行するには、`git -C` と同じように、コマンドの前に `-C DIR` または `--dir DIR` を指定します。各コマンドに `-h` を付けると概要、`--help` を付けると詳しい使い方を表示します。`fdl -V` または `fdl --version` で CLI のバージョンを表示します。

| コマンド | すること |
| --- | --- |
| `fdl help [COMMAND]` | FDL または指定したコマンドの使い方を表示します |
| `fdl host help [COMMAND]` | 公開先を操作するコマンドの使い方を表示します |

`--to HOST` で `fdl:publish` の公開先を選びます。省くと公開先が 1 つならそれを、複数なら `default` を使います。`fdl log` と `fdl url` に `--from URL` を渡すと、手元にプロジェクトがなくても公開データセットを読めます。認証なしでアクセスできる読み取り用 URL を指定します。

## データセットを作る

| コマンド | すること |
| --- | --- |
| `fdl init [--name NAME]` | 現在のフォルダに `datapackage.json`・`README.md`・`.gitignore` を作ります。データセット名を省くとフォルダ名を小文字にして使います |
| `fdl add FILE [--name [SCHEMA.]TABLE] [--type COLUMN=TYPE]... [--encoding ENCODING]` | CSV・JSON・Parquet のファイルをテーブルとして取り込みます。データファイルの名前は中身から決まります。テーブルの名前と列の型は、省くとファイルから決まります。UTF-8 でない文字のファイルは、`--encoding shift_jis` のように文字コードを渡します |
| `fdl remove TABLE` | テーブルを次のコミットから外します。公開済みのバージョンには残ります |
| `fdl check` | 識別子、[説明](/ja/reference/descriptions)、テーブルの参照を検証し、次のコミットが配る文書を一覧にします |
| `fdl status [--to HOST]` | 最後のコミット、そのコミットが公開先にあるか、まだコミットしていない変更を表示します |
| `fdl preview` | 題名、列の数、説明のある列、ガイドを表示します |

## 公開する

| コマンド | すること |
| --- | --- |
| `fdl host` | 公開先の追加と一覧表示に使うコマンドをまとめています |
| `fdl host add [STORE] [--url URL] [--name NAME]` | データセットの公開先を追加します。`STORE` は FDL がファイルを書くフォルダか `s3://` のアドレスで、省くと `site` です。`URL` は読む人がファイルを取得する場所で、フォルダでは省くと `http://localhost:8000/` になります。`NAME` は、公開先が複数あるときに `--to` で選ぶための名前です |
| `fdl host list` | 公開先の名前・URL・ストアを一覧にします |
| `fdl commit [--data-only \| --meta-only] [--to HOST] [-m MESSAGE \| --message MESSAGE]...` | データセットの全体か一部を、変更できないコミットとして固定し、その ID を出力します。前のコミットから変わったところは標準エラーに出します |
| `fdl push [--to HOST] [COMMIT]` | コミットを公開先にコピーし、Iceberg メタデータを書きます |
| `fdl publish [--to HOST] [--minor \| --major] [COMMIT]` | コミットにバージョン番号を付け、最新のバージョンにします。公開先にまだ無いコミットは、先に push します |
| `fdl serve [--to HOST]` | 公開先のフォルダを、その URL で配信します。URL は `http://localhost:8000/` のような、このコンピューターのものに限ります |
| `fdl fetch [--to HOST] [--pushed \| VERSION]` | 公開済みのバージョンか、最新のバージョンを基に最後に push したコミットの DuckLake カタログを取得し、その続きをビルドできるようにします |
| `fdl pin` | 次のコミットのために、[上流のデータセットと識別子を定義するデータセット](/ja/guides/upstreams)の最新のバージョンを記録します |

`commit --data-only` は最新のバージョンの説明を引き継ぎ、`commit --meta-only` はデータを引き継ぎます。`push` と `publish` でコミット ID を省くと、手元の最後のコミットを使います。`publish --minor` は少なくともマイナーバージョンを、`--major` はメジャーバージョンを上げます。

## バージョンを扱う

| コマンド | すること |
| --- | --- |
| `fdl log [--to HOST \| --from URL]` | 公開済みのバージョンを新しい順に一覧にします |
| `fdl url [--to HOST \| --from URL] [--sql] [VERSION]` | バージョンを読む URL か、DuckDB で読む SQL を出力します |
| `fdl diff [--to HOST] OLD NEW` | 2 つのバージョンの間の変更を表示します |
| `fdl restore [--to HOST] [--data-only] VERSION (-m REASON \| --message REASON)...` | 以前のバージョンの内容をもう一度コミットします。`--data-only` で最新の説明を引き継ぎます |
| `fdl expire [--to HOST] VERSION... [--yes] [--resume]` | 古いバージョンのデータを削除します |
| `fdl withdraw [--to HOST] VERSION... [--yes (-m REASON \| --message REASON)]` | 公開したままにできないバージョンのデータを削除します |
| `fdl repair [--to HOST]` | 失われたか壊れたバージョンの一覧を作り直します |
| `fdl mirror [--per-minute N] URL DESTINATION [VERSION]` | 公開済みのバージョンを自分のストアにコピーします。既定の上限は 1 分あたり 200 ファイルです |

`fetch`・`url`・`mirror`・`restore` にはバージョン番号かコミット ID を指定します。最初の 3 つでは省くと `latest` になります。`diff` の比較元と比較先にも `latest` を指定できます。`commit` と `restore` では `-m` を繰り返すと段落を分けられます。

`expire` と `withdraw` にはバージョン番号を指定します。中断した削除を完了するには `expire` に `--resume` を付けます。取り下げの理由は読む人にも表示されます。

`fdl expire` と `fdl withdraw` は、`--yes` を付けるまで、削除するものを表示するだけです。削除は元に戻せません。

## 環境変数

| 変数 | 用途 |
| --- | --- |
| `AWS_ACCESS_KEY_ID`・`AWS_SECRET_ACCESS_KEY`・`AWS_SESSION_TOKEN` | `s3://` のストアの認証情報 |
| `AWS_PROFILE`・`AWS_CONFIG_FILE`・`AWS_SHARED_CREDENTIALS_FILE` | `AWS_ACCESS_KEY_ID` を設定しないときに認証情報を読む AWS の設定 |
| `AWS_REGION` | ストアのリージョン。Cloudflare R2 では `auto` |
| `AWS_ENDPOINT_URL` | Amazon S3 以外のプロバイダーの S3 API のエンドポイント。バケットとプレフィックスは含めません |
| `FDL_AUTHOR_NAME`・`FDL_AUTHOR_EMAIL` | コミットに記録する作者。名前は、指定が無ければ Git の `user.name` を使います。アドレスは、指定したときだけ記録します |
