---
title: コマンド
description: fdl CLI のすべてのコマンドと環境変数、およびそれぞれが読み書きするもの。
---

ソースの `datapackage.json` があるディレクトリで実行します。スクリプトなどで別の場所から実行するには、`git -C` と同じように、コマンドの前に `-C DIR` または `--dir DIR` を指定します。各コマンドに `-h` または `--help` を付けると使い方を表示します。`fdl -V` または `fdl --version` で CLI のバージョンを表示します。

たとえば、`fdl table --help` で表の操作を一覧し、`fdl table add --help` で表の追加方法を確認できます。

`--to HOST` で `.fdl/config.json` の公開先を選びます。省くと公開先が 1 つならそれを、複数なら `default` を使います。`fdl log`・`fdl url`・`fdl diff`・`fdl export` に `--from URL` を渡すと、手元にプロジェクトがなくても HTTP 経由で公開データセットを読めます。認証が必要な公開先は `FDL_TOKEN` または `~/.config/fdl/credentials.toml` で認証します（[認証情報の仕様](/ja/spec/credentials)）。

依存を追加するには `fdl add queria/calendar` を実行します。既定は Queria です。別の[静的レジストリ](/ja/spec/dependencies)を使う場合は `--registry` を指定します。ローカルの表は `fdl table add` で取り込みます。

## データセットを作る

| コマンド | すること |
| --- | --- |
| `fdl init [--name NAME]` | 現在のフォルダに `datapackage.json`・`README.md`・`.gitignore` を作ります。データセット名を省くとフォルダ名を小文字にして使います |
| `fdl table` | テーブルの取り込みと削除に使うコマンドをまとめています |
| `fdl table add FILE [--name [SCHEMA.]TABLE] [--type COLUMN=TYPE]... [--encoding ENCODING]` | CSV・JSON・Parquet のファイルを修飾名 `<schema>.<table>` のテーブルとして取り込みます。入れ子の `STRUCT`/`LIST`/`MAP` や `JSON` 列にも対応し、列 ID と Parquet フッターの統計を記録します。UTF-8 でない文字のファイルは `--encoding shift_jis` のように指定します |
| `fdl table remove TABLE` | テーブルを次のコミットから外します。公開済みのバージョンには残ります |
| `fdl check` | 識別子、[説明](/ja/reference/descriptions)、テーブルの参照を検証し、配布する文書と、各テーブルの題名・列数・説明のある列数・ガイド・キーを一覧にします |
| `fdl status [--to HOST]` | 最後のコミット、そのコミットが公開先にあるか、まだコミットしていない変更を表示します |
| `fdl export [--from URL \| --to HOST] [VERSION] [--meta-only] [-o FILE \| --out-dir DIR]` | 正規化した FDL 目録を標準出力または `-o FILE` に出力します。`--out-dir DIR` では公開先と同じ `datapackage.json` と `assets/<sha256>` の一式を書き出します。`--meta-only` を付けると、手元にデータファイルが無くても説明だけを出力できます |

## 公開する

| コマンド | すること |
| --- | --- |
| `fdl host` | 公開先の追加と一覧表示に使うコマンドをまとめています |
| `fdl host add [STORE] [--url URL] [--name NAME]` | データセットの公開先を追加します。`STORE` は FDL がファイルを書くフォルダか `s3://` のアドレスで、省くと `site` です。`URL` は読む人がファイルを取得する場所で、フォルダでは省くと `http://localhost:8000/` になります。`NAME` は公開先が複数あるときに `--to` で選ぶための名前です |
| `fdl host list` | 公開先の名前・URL・ストアを一覧にします |
| `fdl host remove NAME` | 手元の登録を解除します。公開したファイルは残ります |
| `fdl config show` | この作業環境の設定を JSON で表示します |
| `fdl config ducklake CATALOG [--path PREFIX]` | 外部の DuckLake カタログを指定します。公開先のデータのプレフィックスは既定で `tables/` です |
| `fdl config dbt MANIFEST [--sql] [--import-constraints]` | dbt マニフェストとオプションを設定し直します。使い続けるオプションは毎回指定してください |
| `fdl config unset ducklake` / `fdl config unset dbt` | 指定した設定を解除します。入力ファイルは残ります |
| `fdl config listing --hide-undescribed` / `fdl config unset listing` | 説明のない表の一覧表示をオフにするか、既定に戻します |
| `fdl config migrate` | 移行期間限定。既存の作業場所で一度だけ実行します。UUID を維持して `fdl:id` を `id` に統一し、公開先・DuckLake・dbt・一覧の設定を手元に移します。ID が衝突すると停止します。ビルドや CI には組み込まないでください。 |
| `fdl publish [--to HOST] [-m MESSAGE \| --message MESSAGE]... [--data-only \| --meta-only] [--minor \| --major] [COMMIT]` | 必要に応じて変更をコミットし、公開先へ push して SemVer のバージョン番号を付け、最新のバージョンにします。変更が無ければ `nothing to publish` と表示します |
| `fdl commit [--data-only \| --meta-only] [--to HOST] [-m MESSAGE \| --message MESSAGE]...` | データセットの全体か一部を、変更できないコミットとして固定し、その ID を出力します（公開前に `fdl diff` で確認する場合や、データとメタデータを分けて公開する場合に使います）。前のコミットから変わったところは標準エラーに出します |
| `fdl push [--to HOST] [COMMIT]` | コミットを公開先にコピーし、Iceberg v3 メタデータと静的な REST エンドポイントを書きます |
| `fdl serve [--to HOST]` | 公開先のフォルダをその URL で配信します。URL は `http://localhost:8000/` のような、このコンピューターのものに限ります |
| `fdl ducklake` | DuckLake カタログを扱うコマンドをまとめています |
| `fdl ducklake fetch [--to HOST] [--pushed \| VERSION]` | 公開済みのバージョンか、最新のバージョンを基に最後に push したコミットの DuckLake カタログを取得し、その続きをビルドできるようにします |

未公開のコミットがある場合、`fdl publish` は作業内容がそのコミットと一致するときだけ再試行します。差分がある場合や検査に失敗した場合は停止します。固定した内容を公開するには `fdl publish COMMIT`、変更を含めるには先に `fdl commit` を実行してください。`-m` は新しく作るコミットの説明だけに使います。 未公開コミットがあるときに一部だけを公開する場合は `fdl commit --data-only` または `fdl commit --meta-only` の後に ID を指定してください。 `COMMIT` と `-m`・`--data-only`・`--meta-only` は同時に指定できません。`--data-only` は最新のバージョンの説明を引き継ぎ、`--meta-only` はデータを引き継ぎます。`publish --minor` は少なくともマイナーバージョンを、`--major` はメジャーバージョンを上げます。初回の `publish --minor` で `0.1.0` から始めると、破壊的変更もマイナー更新にとどめます。新しいコミットを `--major` で公開すると `1.0.0` に上がります。

作業中の目録を出力する場合は `fdl export` を使います。版を指定する場合は `fdl export --to HOST VERSION` または `fdl export --from URL VERSION` を使います。取得できない版を作業中の内容で置き換えることはありません。

## 依存関係

詳しくは[依存関係](/ja/guides/upstreams)と[依存関係の仕様](/ja/spec/dependencies)を見てください。

| コマンド | すること |
| --- | --- |
| `fdl add [NAME] OWNER/DATASET[@REQ] [--registry BASE]` | 名前から URL を解決して依存関係を固定します |
| `fdl add NAME URL [--version RANGE]` | `datapackage.json` に依存関係を宣言し、`fdl-lock.json` に解決結果を書き込みます |
| `fdl remove NAME` | `datapackage.json` と `fdl-lock.json` から依存関係を削除します |
| `fdl list` | 宣言した依存関係について、バージョン範囲とロック済みバージョンを一覧にします |
| `fdl lock [--verify]` | 未ロックまたは変更された宣言だけを `fdl-lock.json` に解決します（既にロック済みのバージョンは勝手に上げません）。`--verify` は `fdl-lock.json` が `datapackage.json` および公開先と一致するか検証します  検証には既存の `fdl-lock.json` が必要です。通信前にすべての依存宣言とロックを照合し、各公開先で固定した版と目録のハッシュを検証します。検証ではファイルを作成・更新しません。 |
| `fdl update [NAME...]` | すべて、または指定した依存関係を、宣言した SemVer 範囲に一致する最新の公開バージョンへ更新します |
| `fdl env` | `fdl-lock.json` から `FDL_DEP_<NAME>`・`FDL_DEP_<NAME>_MANIFEST`・`FDL_DEP_<NAME>_VERSION` を出力します（オフライン動作） |
| `fdl run -- COMMAND [ARGS...]` | `fdl-lock.json` の `FDL_DEP_<NAME>*` 環境変数を注入してコマンドを実行します |

## バージョンを扱う

| コマンド | すること |
| --- | --- |
| `fdl log [--to HOST \| --from URL]` | 公開済みのバージョンを新しい順に一覧にします |
| `fdl mirror URL DIRECTORY [--version VERSION] [--interval-ms MS]` | [選択した版を手元に保存](/ja/guides/reading#オフラインで読む)します。コミット ID とデータ・削除元・添付資料・プロファイルの重複を除いたファイル数を JSON で表示します |
| `fdl url [--to HOST \| --from URL] [--sql] [VERSION]` | バージョンを読む URL か、DuckDB で読む `ATTACH` SQL を出力します |
| `fdl diff [--to HOST \| --from URL] OLD NEW` | 2 つのバージョンまたはコミットの間の変更を表示します |
| `fdl repackage --to HOST (-m REASON \| --message REASON)...` | 公開中の最新版のデータと説明で、新しい形式のローカルコミットを作ります |
| `fdl restore [--to HOST] [--data-only] VERSION (-m REASON \| --message REASON)...` | 以前のバージョンの内容をもう一度コミットします。`--data-only` で最新の説明を引き継ぎます |
| `fdl expire [--to HOST] VERSION... [--yes] [--resume]` | 期限切れにするバージョンのデータ、Iceberg メタデータ、プロファイル、参照されなくなったアセット、コミット目録を削除します |
| `fdl repair [--to HOST]` | 失われたか壊れたバージョンの一覧（`datapackage.json`）を `releases/` の記録から作り直します |
| `fdl unlock [--to HOST] [--stopped-owner UUID]` | S3 の書き込みロックを表示します。停止を確認した実行の UUID を指定すると、ロックの更新がないことを確認して解放します |

`fdl repackage --to HOST -m "目録の更新"` は公開先から最新版を読み、手元の変更を含めずにコミットを作ります。公開先と手元のデータセット ID が一致する必要があります。最新版の目録が `datapackage-<ID>.json` にあり、`$schema` が `https://fdl.queria.io/schemas/v2/manifest.json` なら、`fdl:files` の有無にかかわらず `nothing to repackage` と表示して終了します。

新しいコミット ID が表示されたら、`fdl diff --to HOST latest ID` で内容を確認できます。公開先に書き込むのは、別途 `fdl push --to HOST ID` と `fdl publish --to HOST ID` を実行するときです。その間に別のバージョンが公開された場合は、最新版からコミットを作り直してください。

`ducklake fetch`・`url`・`export`・`restore` にはバージョン番号かコミット ID を指定します。最初の 3 つでは省くと `latest` になります。`diff` の比較元と比較先にも `latest` を指定できます。`commit`・`publish`・`restore` では `-m` を繰り返すと段落を分けられます。

`expire` にはバージョン番号を指定します。`--yes` を付けるまでは削除対象を表示するだけです。中断した削除を完了するには `--resume` を付けます。削除は元に戻せません。

## 環境変数

| 変数 | 用途 |
| --- | --- |
| `AWS_ACCESS_KEY_ID`・`AWS_SECRET_ACCESS_KEY`・`AWS_SESSION_TOKEN` | `s3://` のストアの認証情報 |
| `AWS_PROFILE`・`AWS_CONFIG_FILE`・`AWS_SHARED_CREDENTIALS_FILE` | `AWS_ACCESS_KEY_ID` を設定しないときに認証情報を読む AWS の設定 |
| `AWS_REGION` | ストアのリージョン。Cloudflare R2 では `auto` |
| `AWS_ENDPOINT_URL` | Amazon S3 以外のプロバイダーの S3 API のエンドポイント。バケットとプレフィックスは含めません |
| `FDL_AUTHOR_NAME`・`FDL_AUTHOR_EMAIL` | コミットに記録する作者。名前は指定が無ければ Git の `user.name` を使います。アドレスは指定したときだけ記録します |
| `FDL_REGISTRY` | `OWNER/DATASET` を解決する基点の URL です。既定は Queria です。`--registry` を優先します。URL 直指定と既存の依存には影響しません |
| `FDL_TOKEN` | `--from` または `fdl mirror` で指定した公開先だけに送る Bearer トークン（依存先には送りません） |
| `FDL_DEP_<NAME>_TOKEN` | 特定の依存関係 `<name>` に送る Bearer トークン（大文字） |
| `FDL_CREDENTIALS_FILE` | HTTP 認証情報ファイルのパス（既定は `~/.config/fdl/credentials.toml`、Unix ではパーミッション `0600`） |
